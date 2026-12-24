# SPDX-License-Identifier: MIT
"""Driver update: gives an installed Android the drivers of this app's kit. Android's apps and data stay.

Nothing is downloaded and Recovery is not needed. The vendor partition is rebuilt from Google's
original, which stays inside super (vendor.py), with this Mac's own firmware, which the install left
on the ESP. The new vendor goes into unused space and the startup files next to the old ones; only
when all of it is on the disk are both switched over, so an interrupted update leaves the old
Android working and can simply be run again. m1n1 stage 1 (in the startup volume) is not touched:
changing it would need Recovery.
"""
import os, plistlib, subprocess, sys, tempfile
from pathlib import Path
from . import assemble, boot, disk, events, install, vendor

NEEDED = ("super", "init_boot_a", "vendor_boot_a")

class UpdateError(Exception):
    pass

def _diskutil(*a):
    return plistlib.loads(subprocess.run(["diskutil", *a], capture_output=True, check=True).stdout)

def find(whole):
    """{GPT name: device} of Android's partitions on the disk, and its ESP ("esp")."""
    out = {}
    parts = _diskutil("list", "-plist", whole)["AllDisksAndPartitions"][0].get("Partitions", [])
    for p in parts:
        dev = p["DeviceIdentifier"]
        name = _diskutil("info", "-plist", dev).get("IORegistryEntryName", "")
        if p.get("Content") == "EFI":
            out.setdefault("esp", []).append(dev)
        elif name in NEEDED:
            if name in out:
                raise UpdateError(f"two partitions named {name}")
            out[name] = dev
    if any(n not in out for n in NEEDED):
        raise UpdateError("Start Android once, then update.")   # its partitions get their names on the first start
    return out

def _mount_ours(d, esps):
    """The ESP the install made: the one with inquiline.env."""
    for e in esps:
        mnt = d.mount(e)
        if os.path.exists(f"{mnt}/inquiline.env") and os.path.exists(f"{mnt}/vendorfw/firmware.tar"):
            return e, mnt
        subprocess.run(["diskutil", "unmount", e], stdout=subprocess.DEVNULL)
    raise UpdateError("Android's startup partition was not found.")

def _read_all(dev):
    size = _diskutil("info", "-plist", dev)["Size"]
    with open(f"/dev/r{dev}", "rb", buffering=0) as f:
        return f.read(size)

def run(whole, kit, tools, device_class, installed=None):
    if whole is None:
        if os.environ.get("INQ_ALLOW_REAL_DISK") != "1" or os.geteuid() != 0:
            raise PermissionError("refusing to touch the internal disk (needs root and INQ_ALLOW_REAL_DISK=1)")
        whole = disk.dutil().find_system_disk()
    kit, tools = Path(kit or install.engine() / "kit"), Path(tools or install.engine() / "bin")
    parts = find(whole)
    sup, d = parts["super"], disk.dutil()
    size = _diskutil("info", "-plist", sup)["Size"]
    esp, mnt = _mount_ours(d, parts.get("esp", []))
    try:
        with tempfile.TemporaryDirectory(prefix="inq-update-") as work:
            work = Path(work)
            events.step("firmware")
            fw = boot.firmware_files(f"{mnt}/vendorfw")
            with open(f"/dev/r{sup}", "r+b", buffering=0) as f:
                vendor.repair(f, 0)
                stock = work / "vendor_a.erofs"
                vendor.read_stock(f, 0, stock)
                built = assemble.build_vendor(kit, tools, sys.executable, stock, fw, device_class, work, f"/dev/{sup}", 0)
                events.step("initrd")
                img = boot.make_initrd(_read_all(parts["init_boot_a"]), _read_all(parts["vendor_boot_a"]), kit, tools, fw,
                                       list(assemble.device_files(device_class, fw).values()))
                files = boot.esp_files(kit, img)
                events.step("write-vendor")
                vendor.write(f, 0, size, built, before_switch=lambda: boot.stage_esp(mnt, files))
            events.step("esp")
            boot.commit_esp(mnt, files)
    finally:
        subprocess.run(["diskutil", "unmount", esp], stdout=subprocess.DEVNULL)
    install.record_installed(kit, installed)
    events.emit("done")
