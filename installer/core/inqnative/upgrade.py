# SPDX-License-Identifier: MIT
"""Google's newer Android for an installed one. Android's apps and data stay.

Google's image is downloaded to macOS first and checked as a whole; until then nothing on Android's side
changes. Then the partitions that hold the system are written over (their places and sizes are the same in
both versions). There is no room for two systems side by side, so while that runs Android's startup entry is
set aside: a half written system can never start and touch the data. An interrupted update is simply run
again; the checked download is still there. The caller (update.py) then writes our vendor partition and
startup files, as for new drivers, and that brings the startup entry back.
"""
import hashlib, os, shutil
from pathlib import Path
from . import boot, events, gpt, layout, pins, stream

FOLDER = Path("/private/var/tmp/inquiline-android")
SPARE = 2 << 30                       # what macOS keeps free besides the download
SET_ASIDE = boot.ENTRY_FILE + ".updating"

# Google's system. Everything else is this Android's own and is never written: userdata, metadata (the keys of
# the data), misc, persist, frp_persist, desktop_security_*, and recovery_a, where our recorder writes.
SYSTEM = ("super", "vbmeta_a", "init_boot_a", "vendor_boot_a", "boot_a", "pvmfw_a", "dtb_a", "dtbo_a",
          "modem_a", "bluetooth_a", "dsp_a", "keymaster_a")

class UpgradeError(Exception):
    pass

def needed(read, mnt, pin=pins.GOOGLEBOOK):
    """read(name, n): the start of an Android partition. True if it is not Google's version of this app."""
    v = pin["vbmeta"]
    return (Path(mnt) / SET_ASIDE).exists() or hashlib.sha256(read("vbmeta_a", v["size"])).hexdigest() != v["sha256"]

def _hash(path, h):
    with open(path, "rb") as f:
        while b := f.read(8 << 20):
            h.update(b)
    return h

def fetch(folder=FOLDER, pin=pins.GOOGLEBOOK, src=None):
    """Google's zip as a checked file. A download that was cut off goes on where it stopped."""
    folder = Path(folder)
    if folder.is_symlink() or (folder.exists() and folder.stat().st_uid != os.geteuid()):
        raise UpgradeError(f"{folder} is not ours")
    folder.mkdir(mode=0o700, exist_ok=True)
    done, part = folder / f"{pin['zip_sha256']}.zip", folder / f"{pin['zip_sha256']}.part"
    for old in folder.iterdir():
        if old not in (done, part):
            old.unlink()
    if done.exists():
        if _hash(done, hashlib.sha256()).hexdigest() == pin["zip_sha256"]:
            return done
        done.unlink()
    have = part.stat().st_size if part.exists() else 0
    if have > pin["zip_size"]:
        part.unlink(); have = 0
    short = pin["zip_size"] - have + SPARE - shutil.disk_usage(folder).free
    if short > 0:
        raise UpgradeError(f"Free up {-(-short // 10**9)} GB in macOS first. The new Android is downloaded there and deleted afterwards.")
    h = _hash(part, hashlib.sha256()) if have else hashlib.sha256()
    src = src or stream.HttpSource(pin["url"], pin["zip_size"])
    if src.pos != have:                  # goes on with an HTTP Range request
        src.pos, src.resp = have, None
    with open(part, "ab") as f:
        while have < pin["zip_size"]:
            b = src.read(min(stream.CHUNK, pin["zip_size"] - have))
            if not b:
                raise UpgradeError("The download ended early.")
            f.write(b); h.update(b); have += len(b)
            events.progress("download", have, pin["zip_size"])
        f.flush(); os.fsync(f.fileno())
    if h.hexdigest() != pin["zip_sha256"]:
        part.unlink()
        raise UpgradeError("The download was damaged. Try again.")
    os.replace(part, done)
    return done

def _table(zip_path):
    import struct, zlib
    head = open(zip_path, "rb").read(4 << 20)
    fl, el = struct.unpack_from("<HH", head, 26)
    raw = zlib.decompressobj(-15).decompress(head[30 + fl + el:])
    return layout.android_targets(gpt.parse(lambda o, n: raw[o:o + n])[1])

def set_aside(mnt):
    """From here on Android does not start until boot.commit_esp has put the new entry in place."""
    entry = Path(mnt) / boot.ENTRY_FILE
    if entry.exists():
        os.replace(entry, Path(mnt) / SET_ASIDE)
    os.sync()

def back(mnt):
    """The new startup entry is in place: the old one is no longer needed."""
    (Path(mnt) / SET_ASIDE).unlink(missing_ok=True)
    os.sync()

def write(zip_path, parts, mnt, open_part, before=lambda: None, pin=pins.GOOGLEBOOK):
    """parts: {name: (device, offset, size)} as update.find gives them. open_part(device) -> unbuffered file.
    before: runs when all is checked, just before the first change."""
    new = {t.name: t for t in _table(zip_path)}
    for n in SYSTEM:                    # all of it is checked before the first byte is written
        if n not in new or n not in parts:
            raise UpgradeError(f"partition {n} is missing")
        if new[n].size != parts[n][2] and new[n].raw_size != parts[n][2]:
            raise UpgradeError(f"partition {n} has another size")
    files = {}
    try:
        for n in SYSTEM:
            dev = parts[n][0]
            if dev not in files:
                files[dev] = open_part(dev)
        before()
        set_aside(mnt)
        events.step("system")
        writers = [stream.RangeWriter(files[parts[n][0]], parts[n][1], new[n].raw_offset, new[n].raw_size) for n in SYSTEM]
        def on_raw(off, data):
            for w in writers:
                w.feed(off, data)
            events.progress("system", off + len(data), pin["raw_size"])
        stream.stream_zip_entry(stream.FileSource(zip_path), pin, on_raw, quiet=True)
        for w in writers:
            w.close()
        from . import vendor
        for f in files.values():
            vendor._sync(f)
    finally:
        for f in files.values():
            f.close()

def clean(folder=FOLDER):
    shutil.rmtree(folder, ignore_errors=True)
