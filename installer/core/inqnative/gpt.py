# SPDX-License-Identifier: MIT
"""Minimal GPT reader/writer (only what the installer needs)."""
import struct, uuid, zlib
from dataclasses import dataclass

@dataclass
class Part:
    index: int          # 1-based
    name: str
    type_guid: str
    part_guid: str
    first: int          # first LBA
    last: int           # last LBA (inclusive)

    def byte_range(self, sector):
        return self.first * sector, (self.last - self.first + 1) * sector

def _guid(b):
    return str(uuid.UUID(bytes_le=bytes(b))).upper()

def parse(read, sector=512):
    """read(offset, length) -> bytes. Returns (header dict, [Part])."""
    h = read(sector, sector)
    if h[:8] != b"EFI PART":
        raise ValueError("no GPT header")
    hs = struct.unpack_from("<I", h, 12)[0]
    hb = bytearray(h[:hs]); saved = struct.unpack_from("<I", hb, 16)[0]; struct.pack_into("<I", hb, 16, 0)
    if zlib.crc32(hb) != saved:
        raise ValueError("GPT header CRC mismatch")
    lba, n, es, crc = struct.unpack_from("<QIII", h, 72)
    ents = read(lba * sector, n * es)
    if zlib.crc32(ents) != crc:
        raise ValueError("GPT entries CRC mismatch")
    parts = []
    for i in range(n):
        e = ents[i * es:(i + 1) * es]
        if not any(e[:16]):
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        parts.append(Part(i + 1, e[56:128].decode("utf-16le").rstrip("\0"), _guid(e[:16]), _guid(e[16:32]), first, last))
    return {"backup_lba": struct.unpack_from("<Q", h, 32)[0], "entries_lba": lba, "count": n, "entry_size": es}, parts
