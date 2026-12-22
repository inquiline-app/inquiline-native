# SPDX-License-Identifier: MIT
"""Reads Android dynamic-partition (liblp) metadata from the head of a super partition."""
import struct

GEOMETRY_OFFSET = 4096          # LP_PARTITION_RESERVED_BYTES
GEOMETRY_MAGIC = 0x616C4467
HEADER_MAGIC = 0x414C5030

def parse(head):
    """head: at least the first few MiB of super. Returns {name: [(offset_bytes, length_bytes)]}."""
    magic, size, = struct.unpack_from("<II", head, GEOMETRY_OFFSET)
    if magic != GEOMETRY_MAGIC:
        raise ValueError("no liblp geometry")
    max_size, slots, block = struct.unpack_from("<III", head, GEOMETRY_OFFSET + 40)
    m = GEOMETRY_OFFSET + 2 * 4096          # primary metadata, slot 0
    hmagic, major, minor, hsize = struct.unpack_from("<IHHI", head, m)
    if hmagic != HEADER_MAGIC:
        raise ValueError("no liblp metadata header")
    tables = m + hsize
    def desc(o):  # offset, num_entries, entry_size
        return struct.unpack_from("<III", head, m + o)
    p_off, p_n, p_es = desc(80)
    e_off, e_n, e_es = desc(92)
    extents = []
    for i in range(e_n):
        sectors, ttype, tdata, tsrc = struct.unpack_from("<QIQI", head, tables + e_off + i * e_es)
        extents.append((sectors, ttype, tdata))
    out = {}
    for i in range(p_n):
        b = tables + p_off + i * p_es
        name = head[b:b + 36].split(b"\0")[0].decode()
        attrs, first, num, group = struct.unpack_from("<IIII", head, b + 36)
        out[name] = [(tdata * 512, sectors * 512) for sectors, ttype, tdata in extents[first:first + num] if ttype == 0]
    return out
