# SPDX-License-Identifier: MIT
"""Driver update: gives an installed Android the drivers of this app's kit. Android's apps and data stay.

Recovery is not needed, and nothing is downloaded unless this app has a newer Android from Google (upgrade.py). The vendor partition is rebuilt from Google's
original, which stays inside super (vendor.py), with this Mac's own firmware, which the install left
on the ESP. The new vendor goes into unused space and the startup files next to the old ones; only
when all of it is on the disk are both switched over, so an interrupted update leaves the old
Android working and can simply be run again. m1n1 stage 1 (in the startup volume) is not touched:
changing it would need Recovery.
"""
import os, shutil, sys, tempfile
from pathlib import Path
from . import assemble, boot, disk, events, installed as inst, layout, speaker, upgrade, vendor

NEEDED = upgrade.SYSTEM

class UpdateError(Exception):
    pass

def find(whole):
    """{name: (device, offset in it, size)} of Android's partitions, the names of all of them in order if they
    share one partition (None if the disk's own table names them), and the EFI partitions."""
    out, names, esps = {}, None, []
    parts = disk.query("list", "-plist", whole)["AllDisksAndPartitions"][0].get("Partitions", [])
    for p in parts:
        dev = p["DeviceIdentifier"]
        if p.get("Content") == "EFI":
            esps.append(dev)
            continue
        table = None
        if p.get("Content") in ("Linux Filesystem", layout.AREA_TYPE):
            with open(f"/dev/r{dev}", "rb", buffering=0) as f:
                table = layout.read_table(f.read(16384))
        if table:
            names = [n for n, _, _ in table]
            found = [(n, (dev, off, size)) for n, off, size in table]
        else:                               # divided by 0.1 or 0.2: the disk's own table names them, most as Linux ones too
            i = disk.query("info", "-plist", dev)
            found = [(i.get("IORegistryEntryName", ""), (dev, 0, i["Size"]))]
        for name, where in found:
            if name in NEEDED:
                if name in out:
                    raise UpdateError(f"two partitions named {name}")
                out[name] = where
    if any(n not in out for n in NEEDED):
        raise UpdateError("Android was not found on this Mac.")
    return out, names, esps

def _mount_ours(esps):
    """The ESP the install made."""
    for e in esps:
        mnt = disk.mount(e)
        if any(os.path.exists(f"{mnt}/{n}") for n in (boot.ENTRY_FILE, upgrade.SET_ASIDE, "inquiline.env")) and os.path.exists(f"{mnt}/vendorfw/firmware.tar"):
            return e, mnt
        disk.unmount(e)
    raise UpdateError("Android's startup partition was not found.")

def _read_all(where, size=None):
    dev, off, whole = where
    size = size or whole
    with open(f"/dev/r{dev}", "rb", buffering=0) as f:
        f.seek(off)
        return f.read(size)

def run(whole, kit, tools, device_class, installed=None, src=None, folder=upgrade.FOLDER):
    if whole is None:
        if os.environ.get("INQ_ALLOW_REAL_DISK") != "1" or os.geteuid() != 0:
            raise PermissionError("refusing to touch the internal disk (needs root and INQ_ALLOW_REAL_DISK=1)")
        whole = disk.internal()
    kit, tools = Path(kit or inst.engine() / "kit"), Path(tools or inst.engine() / "bin")
    parts, names, esps = find(whole)
    sup, base, size = parts["super"]
    esp, mnt = _mount_ours(esps)
    try:
        with tempfile.TemporaryDirectory(prefix="inq-update-") as work:
            work = Path(work)
            events.step("firmware")
            fw = boot.firmware_files(f"{mnt}/vendorfw")
            mine = assemble.mac_files(fw)
            newer = upgrade.needed(lambda n, size: _read_all(parts[n], -(-size // 4096) * 4096)[:size], mnt)
            if newer:
                events.step("download")
                upgrade.write(upgrade.fetch(folder, src=src), parts, mnt, lambda d: open(f"/dev/r{d}", "r+b", buffering=0),
                              before=lambda: inst.updating(installed))
            with open(f"/dev/r{sup}", "r+b", buffering=0) as f:
                vendor.repair(f, base)
                stock = work / "vendor_a.erofs"
                vendor.read_stock(f, base, stock)
                # a Mac installed before this has no speaker tuning yet: it goes next to the firmware, in one move
                keep = Path(mnt) / "vendorfw" / speaker.FOLDER
                mine_fw = work / "vendorfw"
                mine_fw.mkdir()
                if keep.exists():
                    shutil.copytree(keep, mine_fw / speaker.FOLDER)
                built = assemble.build_vendor(kit, tools, sys.executable, stock, fw, mine, work, f"/dev/{sup}", base, mine_fw)
                events.step("initrd")
                img = boot.make_initrd(_read_all(parts["init_boot_a"]), _read_all(parts["vendor_boot_a"]), kit, tools, fw,
                                       list(mine.values()))
                files = {**boot.esp_files(kit, img, boot.partition_uuid(esp), names), **boot.startup_files(kit, mnt, device_class)}
                events.step("write-vendor")
                vendor.write(f, base, size, built, before_switch=lambda: boot.stage_esp(mnt, files))
            events.step("esp")
            boot.commit_esp(mnt, files)
            upgrade.back(mnt)
            boot.keep_speakers(work / "vendorfw", mnt)
    finally:
        disk.unmount(esp)
    inst.record(kit, installed)
    upgrade.clean(folder)
    events.emit("done")
