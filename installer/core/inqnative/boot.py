# SPDX-License-Identifier: MIT
"""Boot step: make the new partitions startable.

  ESP:  m1n1/boot.bin (m1n1 stage 2 + device trees + silent U-Boot), Image (our kernel, EFI stub),
        initrd.img (Google's first-stage ramdisk + our changes, built here: initrd.py),
        inquiline.env (kernel command line; U-Boot boots Image with bootefi), vendorfw/ (Asahi's firmware package).
  Stub: the "InquilineOS" APFS container becomes a minimal macOS boot volume with its own
        recoveryOS, from this Mac's Apple files (Asahi's StubInstaller, vendored, MIT), and
        m1n1 stage 1 pointing at our ESP. Its recoveryOS finishes the install (step2.sh:
        bputil + kmutil, with the Mac owner's password) the first time the user picks it in
        Startup Options.
Chain: Apple logo → m1n1 stage 1 → m1n1 stage 2 → U-Boot → Linux kernel → inqinit → Android init.
"""
import contextlib, json, os, plistlib, shutil, subprocess, sys, tarfile, tempfile, zlib
from pathlib import Path
from . import asahi_path  # noqa: F401
from . import events, initrd

# Kernel command line (pinned with Google's build: the vbmeta digest is that build's).
# console=ttynull + logo.nologo: no kernel text or penguin on screen at start or shutdown.
CMDLINE = ("appledrm.show_notch=1 console=ttynull consoleblank=0 log_buf_len=16M quiet loglevel=1 "
           "vt.global_cursor_default=0 logo.nologo panic=0 root=/dev/ram0 rdinit=/inqinit "
           "androidboot.hardware=android-desktop androidboot.hardware.platform=android-desktop "
           "androidboot.slot_suffix=_a androidboot.boot_devices=soc/27bcc0000.nvme "
           "androidboot.vbmeta.size=7680 androidboot.vbmeta.hash_alg=sha256 "
           "androidboot.vbmeta.digest=9118d58c024a0b43fef17a1dcdf6b999b5ea9cbc053fd4377d5d78c445b15692 "
           "androidboot.vbmeta.device_state=unlocked androidboot.verifiedbootstate=orange "
           "androidboot.veritymode=enforcing printk.devkmsg=on "
           "androidboot.vendor.apex.com.android.hardware.keymint.strongbox.desktop=none "
           "androidboot.vendor.apex.com.android.hardware.audio.desktop=none "
           "firmware_class.path=/vendor/firmware")

# U-Boot reads this (env import -t) and boots Image + initrd.img through the kernel's EFI stub.
ENV = f"bootargs={CMDLINE}\n"

NAME = "Inquiline Native"

class BootError(Exception):
    pass

def _read_part(dev, state, name):
    e = next(x for x in state["entries"] if x[0] == name)
    off, size = e[1], e[2]
    with open(dev, "rb", buffering=0) as f:
        f.seek(off)
        return f.read(size)

def firmware_files(pkg_dir):
    """{name: bytes} from Asahi's firmware.tar (hard links resolved)."""
    out = {}
    with tarfile.open(Path(pkg_dir) / "firmware.tar") as t:
        for m in t.getmembers():
            if m.isfile():
                out[m.name] = t.extractfile(m).read()
            elif m.islnk():
                out[m.name] = out[m.linkname]
    return out

def build_initrd(state, kit, tools, pkg_dir, device_class):
    from .assemble import device_files
    fw = firmware_files(pkg_dir)
    dev = f"/dev/r{state['area']['dev']}"
    return make_initrd(_read_part(dev, state, "init_boot_a"), _read_part(dev, state, "vendor_boot_a"),
                       kit, tools, fw, list(device_files(device_class, fw).values()))

def make_initrd(init_boot, vendor_boot, kit, tools, fw, device_files):
    mine = {n: fw[n] for n in device_files if n.startswith("brcm/")}
    reg = {n: (Path(kit) / "guest/gbnet/firmware" / n).read_bytes() for n in ("regulatory.db", "regulatory.db.p7s")}
    return initrd.build(init_boot, vendor_boot, mine, reg, (Path(kit) / "boot/inqinit").read_bytes(), str(Path(tools) / "lz4"))

def esp_files(kit, initrd_img):
    """Everything on the ESP that comes from our kit: {path: bytes}."""
    kit = Path(kit)
    return {"m1n1/boot.bin": (kit / "boot/boot.bin").read_bytes(), "Image": (kit / "boot/Image").read_bytes(),
            "initrd.img": initrd_img, "inquiline.env": ENV.encode()}

def stage_esp(mnt, files):
    """Writes the files next to the ones in use, on the disk for good. commit_esp switches to them."""
    for n, b in files.items():
        p = Path(mnt) / (n + ".new")
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "wb") as f:
            f.write(b); f.flush(); os.fsync(f.fileno())
        if p.read_bytes() != b:
            raise BootError(f"startup file differs after writing: {n}")

def commit_esp(mnt, files):
    for n in files:
        os.replace(Path(mnt) / (n + ".new"), Path(mnt) / n)
    subprocess.run(["sync"])

def fill_esp(state, kit, pkg_dir, initrd_img):
    from .disk import dutil
    d = dutil()
    esp = state["esp"]["dev"]
    mnt = d.mount(esp)
    try:
        files = esp_files(kit, initrd_img)
        stage_esp(mnt, files)
        commit_esp(mnt, files)
        if os.path.exists(f"{mnt}/vendorfw"):
            shutil.rmtree(f"{mnt}/vendorfw")
        shutil.copytree(pkg_dir, f"{mnt}/vendorfw")
        subprocess.run(["sync"])
    finally:
        subprocess.run(["diskutil", "unmount", esp], stdout=subprocess.DEVNULL)

class LocalPkg:
    """zipfile.ZipFile look-alike over the Apple files the app fetched (index.json from
    AppleFiles.swift keeps each entry's size, CRC and attributes)."""
    class Info:
        def __init__(self, name, size, crc, attr, is_dir=False):
            self.filename, self.file_size, self.CRC, self.external_attr, self._dir = name, size, crc, attr, is_dir
        def is_dir(self):
            return self._dir

    def __init__(self, root):
        self.root = Path(root)
        idx = json.loads((self.root / "index.json").read_text())
        self.files = {e["name"]: self.Info(e["name"], e["size"], e["crc"], e["attr"]) for e in idx}
        dirs = set()
        for n in self.files:
            parts = n.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                dirs.add("/".join(parts[:i]) + "/")
        self.dirs = {n: self.Info(n, 0, 0, 0o40755 << 16, True) for n in dirs}

    def getinfo(self, name):
        if name in self.files:
            return self.files[name]
        raise KeyError(name)

    def open(self, name):
        if name not in self.files:
            raise KeyError(name)
        return open(self.root / name, "rb")

    def infolist(self):
        return sorted(self.dirs.values(), key=lambda i: i.filename) + sorted(self.files.values(), key=lambda i: i.filename)

    def verify(self, skip=()):
        """CRC of every file (the app downloads them; zip CRCs catch any damage)."""
        for n, i in self.files.items():
            if n in skip:
                continue
            c = 0
            with open(self.root / n, "rb") as f:
                while b := f.read(1 << 20):
                    c = zlib.crc32(b, c)
            if c != i.CRC or (self.root / n).stat().st_size != i.file_size:
                raise BootError(f"Apple file damaged: {n}")

def system_volume_uuid(vgid):
    """UUID of a macOS System volume by its volume group. Not from cur_os.sys_volume: for the running
    macOS that is the mounted snapshot (disk4s1s1), whose UUID does not exist in recoveryOS."""
    r = subprocess.run(["diskutil", "apfs", "listVolumeGroups", "-plist"], capture_output=True, check=True)
    for c in plistlib.loads(r.stdout)["Containers"]:
        for g in c["VolumeGroups"]:
            if g["APFSVolumeGroupUUID"] == vgid:
                for v in g["Volumes"]:
                    if v["Role"] == "System":
                        info = plistlib.loads(subprocess.run(["diskutil", "info", "-plist", v["DeviceIdentifier"]],
                                                             capture_output=True, check=True).stdout)
                        return info["VolumeUUID"]
    raise BootError("could not find the macOS system volume")

def make_startup_disk(ins, owner, password):
    """Makes the new volume the startup disk, so that holding the power button opens its own
    recoveryOS at once (Asahi's step 1 does the same). step2.sh gives macOS back at the end.
    Not fatal: without it step2.sh does this itself, at the cost of one more trip to Recovery."""
    if not (owner and password):
        return False
    events.step("bless")
    r = subprocess.run(["bless", "--setBoot", "--device", "/dev/" + ins.osi.sys_volume, "--user", owner, "--stdinpass"],
                       input=password.encode(), stdout=sys.stderr)
    return r.returncode == 0

def install_stub(state, kit, apple_dir, owner=None, password=None):
    """Asahi's stub install into the InquilineOS container, then m1n1 stage 1."""
    import util, stub, osenum, system, m1n1
    from .disk import dutil
    util.DISTRO = stub.DISTRO = NAME
    sysinfo = system.SystemInfo()
    d = dutil()
    sysdisk = d.find_system_disk()
    parts = d.get_partitions(sysdisk)
    osinfo = osenum.OSEnum(sysinfo, d, sysdisk)
    osinfo.collect(parts)
    cur_os = next((o for p in parts for o in (p.os or []) if o.version and sysinfo.boot_uuid == o.vgid), None)
    if cur_os is None:
        raise BootError("could not find the running macOS")
    stub_disk = state["stub"]
    sparts = parts if stub_disk.startswith(sysdisk + "s") else d.get_partitions(stub_disk.rsplit("s", 1)[0])
    part = next(p for p in sparts if p.name == stub_disk)

    pkg = LocalPkg(apple_dir)
    ins = stub.StubInstaller(sysinfo, d, osinfo)
    ins.pkg = pkg
    ins.install_version = "13.5"
    ins.owner = owner
    # step2.sh makes macOS the startup disk again at the end (Android only from Startup Options).
    ins.macos_volume = system_volume_uuid(cur_os.vgid)
    with tempfile.TemporaryDirectory(prefix="inq-stub-") as t:
        # StubInstaller reads logo.icns and step2/ from the working directory.
        shutil.copytree(Path(asahi_path._here) / "step2", f"{t}/step2")
        shutil.copyfile("/System/Library/Extensions/IOStorageFamily.kext/Contents/Resources/Internal.icns", f"{t}/logo.icns")
        cwd = os.getcwd()
        os.chdir(t)
        try:
            ins.prepare_volume(part)
            ins.check_volume()
            ins.install_files(cur_os)
        finally:
            os.chdir(cwd)
    esp_uuid = state["esp"]["uuid"].lower()
    m1n1.build(str(Path(kit) / "boot/m1n1-stage1.bin"), ins.boot_obj_path,
               [f"chosen.asahi,efi-system-partition={esp_uuid}", f"chainload={esp_uuid};m1n1/boot.bin"])
    blessed = make_startup_disk(ins, owner, password)     # before prepare_for_step2 hides the volume
    ins.prepare_for_step2()
    return {"vgid": ins.osi.vgid, "system": ins.osi.system, "blessed": blessed}

def run(state, kit, tools, apple_dir, pkg_dir, device_class, owner=None, password=None):
    with contextlib.redirect_stdout(sys.stderr):      # Asahi code prints progress text
        events.step("initrd")
        img = build_initrd(state, kit, tools, pkg_dir, device_class)
        events.step("esp")
        fill_esp(state, kit, pkg_dir, img)
        events.step("stub")
        LocalPkg(apple_dir).verify()
        return install_stub(state, kit, apple_dir, owner, password)
