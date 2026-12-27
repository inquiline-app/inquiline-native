# SPDX-License-Identifier: MIT
"""Which Android partitions go on the Mac, taken from the GPT inside Google's image.

Slot _a only (A/B updates do not apply: the Mac is updated by this installer), no
ChromeOS kernel/root slots, no OTA recovery or crash-dump areas. userdata is new and
sized by the user; everything else keeps its size from Google's image.
"""
import re
from dataclasses import dataclass

SKIP = re.compile(r"^(KERN-|ROOT-|ota_recovery|rawdump)|_b$")
MiB = 1 << 20
LINUX_TYPE = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"
USERDATA_MIN = 12 << 30          # Android's /data; with the system partitions the app's 32 GB minimum

@dataclass
class Target:
    name: str
    type_guid: str
    size: int                    # bytes, MiB-aligned
    raw_offset: int = None       # where it sits in Google's raw image (None: not copied)
    raw_size: int = 0

def android_targets(raw_parts, sector=512):
    out = []
    for p in sorted(raw_parts, key=lambda p: p.first):
        if SKIP.search(p.name) or p.name == "userdata":
            continue
        off, size = p.byte_range(sector)
        out.append(Target(p.name, p.type_guid, -(-size // MiB) * MiB, off, size))
    return out

# macOS sees ONE partition for all of Android ("Root" of Aurora's installer). The images are written at
# planned offsets inside it, and at every start our early Linux tool (inqpart) shows them to Android as
# partitions of their own, by the table written here. The disk's partition table is never changed.
AREA_TYPE = "B6FA30DA-92D2-4A9A-96F1-871EC6486200"   # the same partition as made by 0.1 and 0.2
HEADER = MiB                                          # area starts with the layout table

def plan(raw_parts, userdata_size):
    """[(Target, offset_in_area)] for the Android area, header first."""
    out, off = [], HEADER
    for t in android_targets(raw_parts) + [Target("userdata", LINUX_TYPE, max(USERDATA_MIN, userdata_size // MiB * MiB))]:
        out.append((t, off)); off += t.size
    return out, off

def fit(raw_parts, area_bytes):
    """Plan for the area macOS actually created (diskutil may take 128 MiB of it for an
    Apple_Boot partition): userdata gets whatever is left."""
    fixed = HEADER + sum(t.size for t in android_targets(raw_parts))
    userdata = (area_bytes - fixed) // MiB * MiB
    if userdata < USERDATA_MIN:
        raise ValueError("Android area too small")
    return plan(raw_parts, userdata)[0]

def area_size(raw_parts, userdata_size):
    return plan(raw_parts, userdata_size)[1]

ROOT_MARK = b"INQROOT1".ljust(4096, b"\0")            # root.img of our package for Aurora's installer

def root_header(entries):
    """The same table behind the block Aurora's installer wrote, which stays as it is."""
    h = header(entries)
    assert not any(h[-len(ROOT_MARK):])
    return h[:-len(ROOT_MARK)]

def read_table(first):
    """[(name, offset, size)] from the start of the partition (at least 16 KiB of it), or None."""
    import struct, zlib
    for at in (0, len(ROOT_MARK)):
        magic, count, crc = struct.unpack_from("<8sII", first, at)
        body = first[at + 16:at + 16 + count * 68] if magic == b"INQAREA1" and count <= 64 else b""
        if body and zlib.crc32(body) == crc:
            rows = (struct.unpack_from("<36s16sQQ", body, i * 68) for i in range(count))
            return [(n.rstrip(b"\0").decode(), off, size) for n, _, off, size in rows]
    return None

def header(entries):
    """Layout table read by inqpart: magic, count, then name/type/offset/size per entry (little endian)."""
    import struct, uuid, zlib
    body = b"".join(struct.pack("<36s16sQQ", t.name.encode(), uuid.UUID(t.type_guid).bytes_le, off, t.size) for t, off in entries)
    h = struct.pack("<8sII", b"INQAREA1", len(entries), zlib.crc32(body)) + body
    assert len(h) <= HEADER
    return h + bytes(HEADER - len(h))
