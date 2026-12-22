#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Proves the macOS-side partitioning on a throwaway raw disk image (never the real disk):
an APFS container standing in for macOS fills the image; we shrink it with Asahi's rule,
then add the stub container, the ESP and the Android area with diskutil exactly as on a
real Mac, and write the area's layout table. Usage: partition_image.py IMAGE.raw [SIZE_GB]"""
import json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inqnative import disk, google, layout
img = sys.argv[1]; size_gb = int(sys.argv[2]) if len(sys.argv) > 2 else 100
GB = 1 << 30
assert not os.path.exists(img), f"{img} exists"
open(img, "wb").truncate(size_gb * GB)      # sparse file
out = subprocess.run(["hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage", "-nomount", img],
                     check=True, stdout=subprocess.PIPE, text=True).stdout
dev = out.split()[0].removeprefix("/dev/")
try:
    subprocess.run(["diskutil", "partitionDisk", dev, "GPT", "APFS", "FakeMacOS", "100%"], check=True, stdout=subprocess.PIPE)
    raw_parts = google.remote_gpt()
    d = disk.dutil()
    macos = [p for p in d.get_partitions(dev) if p.type == "Apple_APFS"][0].name
    disk.shrink_container(d, macos, disk.macos_min_size(d, macos))
    stub = d.addPartition(macos, "apfs", "Inquiline Native", int(2.5 * GB))
    entries, area = layout.plan(raw_parts, 20 * GB)
    created = disk.add_partitions(d, stub.name, [("esp", layout.ESP_TYPE, layout.ESP_SIZE), ("android", layout.AREA_TYPE, area)])
    disk.format_esp(created[0]["dev"])
    entries = layout.fit(raw_parts, created[1]["size"])
    with open(f"/dev/r{created[1]['dev']}", "r+b", buffering=0) as f:
        f.write(layout.header(entries))
    subprocess.run(["diskutil", "list", dev])
    json.dump({"disk": dev, "created": created, "entries": [(t.name, o, t.size) for t, o in entries]},
              open(img + ".json", "w"), indent=1)
    print("PASS", len(entries), "Android partitions planned in", created[1]["dev"])
finally:
    subprocess.run(["hdiutil", "detach", dev], stdout=subprocess.PIPE)
