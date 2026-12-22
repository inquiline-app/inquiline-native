# SPDX-License-Identifier: MIT
"""Install flow. Targets: a test disk image (any user, safe) or the Mac's internal disk
(root; refused unless INQ_ALLOW_REAL_DISK=1, so nothing repartitions a real Mac by accident)."""
import json, os, subprocess, sys
from pathlib import Path
from . import assemble, boot, disk, events, google, layout, stream

GB = 1 << 30
STUB_SIZE = int(2.5 * GB)

class ImageTarget:
    """A sparse raw file with a fake macOS APFS container, attached like a real disk."""
    def __init__(self, path, size_gb=100):
        self.path = path
        if not os.path.exists(path):
            open(path, "wb").truncate(size_gb * GB)
            self.attach()
            subprocess.run(["diskutil", "partitionDisk", self.dev, "GPT", "APFS", "FakeMacOS", "100%"], check=True, stdout=subprocess.PIPE)
        else:
            self.attach()
        self.skip_zero = True
    def attach(self):
        out = subprocess.run(["hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage", "-nomount", self.path],
                             check=True, stdout=subprocess.PIPE, text=True).stdout
        self.dev = out.split()[0].removeprefix("/dev/")
    def close(self):
        subprocess.run(["hdiutil", "detach", self.dev], stdout=subprocess.PIPE)

class InternalTarget:
    def __init__(self):
        if os.environ.get("INQ_ALLOW_REAL_DISK") != "1" or os.geteuid() != 0:
            raise PermissionError("refusing to touch the internal disk (needs root and INQ_ALLOW_REAL_DISK=1)")
        d = disk.dutil(); self.dev = d.find_system_disk(); self.skip_zero = False
    def close(self): pass

SLACK = 256 * (1 << 20)          # diskutil may keep some of the area (alignment, Apple_Boot)

def userdata_for(android_bytes):
    """userdata size when Android gets android_bytes in all (stub, ESP and the area included)."""
    return android_bytes - STUB_SIZE - layout.fixed_size(google.remote_gpt()) - SLACK - 128 * (1 << 20)

def partition(target, userdata_bytes, state):
    d = disk.dutil()
    raw_parts = google.remote_gpt()
    macos = [p for p in d.get_partitions(target.dev) if p.type == "Apple_APFS"][0].name
    entries, area = layout.plan(raw_parts, userdata_bytes)
    area += SLACK
    need = STUB_SIZE + layout.ESP_SIZE + area + 128 * (1 << 20)
    cur = d.get_partition_info(macos).size
    free_after = sum(p.size for p in d.get_partitions(target.dev) if p.free and p.offset > d.get_partition_info(macos).offset)
    if free_after < need:
        disk.shrink_container(d, macos, cur - (need - free_after))
    events.step("partitions")
    stub = d.addPartition(macos, "apfs", "InquilineOS", STUB_SIZE)   # real Mac: Asahi StubInstaller fills it; the app finds it by this name
    created = disk.add_partitions(d, stub.name, [("esp", layout.ESP_TYPE, layout.ESP_SIZE), ("android", layout.AREA_TYPE, area)])
    disk.format_esp(created[0]["dev"])
    entries = layout.fit(raw_parts, created[1]["size"])
    with open(f"/dev/r{created[1]['dev']}", "r+b", buffering=0) as f:
        f.write(layout.header(entries))
    state.update(stub=stub.name, esp=created[0], area=created[1],
                 entries=[(t.name, o, t.size, t.raw_offset, t.raw_size) for t, o in entries])
    return state

def write_android(target, state, src=None):
    events.step("download")
    f = open(f"/dev/r{state['area']['dev']}", "r+b", buffering=0)
    targets = {n: layout.Target(n, None, s, ro, rs) for n, o, s, ro, rs in state["entries"]}
    offs = {n: o for n, o, *_ in state["entries"]}
    ws = google.stream_to(targets, lambda t: stream.RangeWriter(f, offs[t.name], t.raw_offset, t.raw_size, skip_zero=target.skip_zero), src=src)
    # Android formats userdata/metadata itself on first boot: clear their first MiB.
    for n in ("userdata",):
        f.seek(offs[n]); f.write(bytes(1 << 20))
    f.close()
    state["written"] = sum(w.written for w in ws)
    return state

def engine():
    """The app's engine folder: python/, bin/ (our tool builds) and kit/ side by side."""
    return Path(sys.executable).resolve().parents[2]

def kit_info(kit):
    """{"id", "build"} of the driver kit in the app (build.sh writes it)."""
    p = Path(kit) / "version.json"
    return json.loads(p.read_text()) if p.exists() else {"id": "dev", "build": 0}

INSTALLED = Path("/Library/Application Support/Inquiline Native/installed.json")

def record_installed(kit, path=None):
    """Tells the app which drivers Android has now (world-readable; the app compares it with its own kit)."""
    path = Path(path or INSTALLED)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps({"kit": kit_info(kit), "android": google.pins.GOOGLEBOOK["zip_sha256"]}))
    tmp.chmod(0o644)
    tmp.replace(path)

def assemble_vendor(target, state, opts):
    e = engine()
    sup = next(x for x in state["entries"] if x[0] == "super")
    _, off, size, _, raw_size = sup
    return assemble.run(f"/dev/r{state['area']['dev']}", off, raw_size,
                        kit=opts.get("kit") or e / "kit", tools=opts.get("tools") or e / "bin",
                        apple_dir=opts["apple_dir"], device_class=opts["device_class"],
                        pkg_dir=opts["vendorfw"], als_dir=opts.get("als_dir"),
                        block_dev=f"/dev/{state['area']['dev']}")

def run(target, userdata_bytes, state_path, download=True, src=None, opts=None):
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    try:
        if "area" not in state:
            partition(target, userdata_bytes, state); json.dump(state, open(state_path, "w"), indent=1)
        if not download:
            events.step("download", status="skipped")
            events.emit("done", state=state_path, demo=True)
            return
        if "written" not in state:
            write_android(target, state, src=src); json.dump(state, open(state_path, "w"), indent=1)
        if "vendor" not in state:
            state["vendor"] = assemble_vendor(target, state, opts or {}); json.dump(state, open(state_path, "w"), indent=1)
        if "boot" not in state:
            o, e = opts or {}, engine()
            state["boot"] = boot.run(state, o.get("kit") or e / "kit", o.get("tools") or e / "bin", o["apple_dir"],
                                     o["vendorfw"], list(assemble.DEVICES[o["device_class"]].values()),
                                     owner=o.get("owner"), password=o.get("password"))
            json.dump(state, open(state_path, "w"), indent=1)
        o = opts or {}
        record_installed(o.get("kit") or engine() / "kit", o.get("installed"))
        events.emit("done", state=state_path)
    finally:
        target.close()
