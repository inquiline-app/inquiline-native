#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Streams Google's recovery image from dl.google.com into the Android area of a test image
made by partition_image.py, verifying both pinned SHA-256s. Usage: stream_image.py IMAGE.raw"""
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inqnative import google, layout, stream, events
img = sys.argv[1]; meta = json.load(open(img + ".json"))
out = subprocess.run(["hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage", "-nomount", img],
                     check=True, stdout=subprocess.PIPE, text=True).stdout
dev = out.split()[0].removeprefix("/dev/"); area = f"/dev/r{dev}s5"
assert meta["created"][1]["dev"].endswith("s5")
try:
    raw_parts = google.remote_gpt()
    entries, _ = layout.plan(raw_parts, 20 << 30)
    f = open(area, "r+b", buffering=0)
    t0 = time.time()
    writers = google.stream_to({t.name: t for t, _ in entries},
        lambda t: stream.RangeWriter(f, dict((x.name, o) for x, o in entries)[t.name], t.raw_offset, t.raw_size, skip_zero=True))
    print(f"\nPASS: verified zip+raw sha256, wrote {sum(w.written for w in writers)/2**30:.2f} GiB in {time.time()-t0:.0f}s")
finally:
    subprocess.run(["hdiutil", "detach", dev], stdout=subprocess.PIPE)
