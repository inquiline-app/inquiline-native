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
ESP_SIZE = 512 * MiB
ESP_TYPE = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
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

# macOS's diskutil cannot make small partitions (it inserts 128 MiB gaps and refuses
# 4-8 MiB ones), and cannot name them. So macOS creates ONE "Android area" partition;
# the images are written at planned offsets inside it, and on first boot our early
# Linux tool (inqpart) turns the area into the named GPT partitions in place (no data moves).
AREA_TYPE = "B6FA30DA-92D2-4A9A-96F1-871EC6486200"   # Inquiline Native Android area (unsplit)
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

def fixed_size(raw_parts):
    """Everything except userdata, including the ESP."""
    return ESP_SIZE + HEADER + sum(t.size for t in android_targets(raw_parts))

def header(entries):
    """Layout table read by inqpart: magic, count, then name/type/offset/size per entry (little endian)."""
    import struct, uuid, zlib
    body = b"".join(struct.pack("<36s16sQQ", t.name.encode(), uuid.UUID(t.type_guid).bytes_le, off, t.size) for t, off in entries)
    h = struct.pack("<8sII", b"INQAREA1", len(entries), zlib.crc32(body)) + body
    assert len(h) <= HEADER
    return h + bytes(HEADER - len(h))
