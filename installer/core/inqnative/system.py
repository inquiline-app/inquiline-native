# SPDX-License-Identifier: MIT
"""Android's part of an installation made by Aurora's installer.

Aurora's installer divides the disk, makes the startup volume, gathers this Mac's own firmware and
writes the startup files. This step then fills its "Root" partition with Android, straight from
Google, and rebuilds the vendor partition for this Mac. It touches that partition and the mounted
EFI partition, nothing else.
"""
import os, sys, tempfile
from pathlib import Path
from . import assemble, boot, disk, events, google, layout, stream, vendor

class SystemError_(Exception):
    pass

def fill(root_dev, esp, kit, tools, src=None, skip_zero=False):
    """root_dev: the partition, e.g. disk0s6. esp: where the EFI partition is mounted."""
    esp = Path(esp)
    fw = boot.firmware_files(esp / "vendorfw")
    files = assemble.mac_files(fw)                       # before the long download
    size = disk.query("info", "-plist", root_dev)["Size"]
    raw = google.remote_gpt()
    entries = layout.fit(raw, size)
    offs = {t.name: o for t, o in entries}
    with open(f"/dev/r{root_dev}", "r+b", buffering=0) as f:
        if f.read(len(layout.ROOT_MARK)) != layout.ROOT_MARK:
            raise SystemError_("this partition was not prepared for Android")
        events.step("download")
        google.stream_to({t.name: t for t, _ in entries},
                         lambda t: stream.RangeWriter(f, offs[t.name], t.raw_offset, t.raw_size, skip_zero=skip_zero), src=src)
        f.seek(offs["userdata"]); f.write(bytes(1 << 20))     # Android formats it on the first start
        sup = next(t for t, _ in entries if t.name == "super")
        with tempfile.TemporaryDirectory(prefix="inq-system-") as work:
            work = Path(work)
            stock = work / "vendor_a.erofs"
            vendor.read_stock(f, offs["super"], stock)
            built = assemble.build_vendor(kit, tools, sys.executable, stock, fw, files, work, f"/dev/{root_dev}", offs["super"], esp / "vendorfw")
            events.step("write-vendor")
            vendor.write(f, offs["super"], sup.raw_size, built)
        def part(name):
            t = next(t for t, _ in entries if t.name == name)
            f.seek(offs[name]); return f.read(t.size)
        events.step("initrd")
        img = boot.make_initrd(part("init_boot_a"), part("vendor_boot_a"), kit, tools, fw, list(files.values()))
        new = boot.esp_files(kit, img, boot.partition_uuid(esp), [t.name for t, _ in entries])
        boot.stage_esp(esp, new); boot.commit_esp(esp, new)
        # Last: only with the table in place does a start find Android.
        f.seek(len(layout.ROOT_MARK)); f.write(layout.root_header(entries)); os.fsync(f.fileno())
