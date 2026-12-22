# SPDX-License-Identifier: MIT
"""vendor_a inside super: read the stock one out, put the rebuilt one back.

super is Google's, written byte for byte. Ours goes into its unused space (4.8 GB) and every liblp
metadata copy (primary and backup, all slots) is pointed at it, with fresh hashes.
Works on a raw disk device (whole, aligned 4 KiB writes) or an image file.
"""
import fcntl, hashlib, os, struct
from . import pins

u32 = lambda b, o: struct.unpack_from("<I", b, o)[0]
ALIGN = 1 << 20
BLOCK = 4096

class VendorError(Exception):
    pass

def _read(f, off, n):
    """Aligned read for raw devices."""
    a = off - off % BLOCK
    end = -(-(off + n) // BLOCK) * BLOCK
    f.seek(a)
    return f.read(end - a)[off - a: off - a + n]

def _valid(m):
    if u32(m, 0) != 0x414C5030 or not 80 <= u32(m, 8) <= 4096:
        return False
    hs = u32(m, 8)
    h = bytearray(m[:hs]); h[12:44] = bytes(32)
    return hashlib.sha256(h).digest() == m[12:44] and hashlib.sha256(m[hs:hs + u32(m, 44)]).digest() == m[48:80]

def _metadata(f, base):
    g = _read(f, base + 4096, 4096)
    gg = bytearray(g[:u32(g, 4)]); gg[8:40] = bytes(32)
    if hashlib.sha256(gg).digest() != g[8:40]:
        raise VendorError("liblp geometry checksum")
    size, count, block = struct.unpack_from("<III", g, 40)
    records, ranges = [], []
    copies = [(base + 12288 + slot * size, bytearray(_read(f, base + 12288 + slot * size, size)))
              for slot in range(count * 2)]          # primary copies, then backups
    good = next((m for _, m in copies if _valid(m)), None)
    if good is None:
        raise VendorError("liblp metadata checksum")
    for pos, m in copies:
        if not _valid(m):          # half written when the power went: take a good copy instead
            m = bytearray(good)
        hs = u32(m, 8)
        po, pc, ps = struct.unpack_from("<III", m, 80)
        eo, ec, es = struct.unpack_from("<III", m, 92)
        for i in range(ec):
            n, kind, target, src = struct.unpack_from("<QIQI", m, hs + eo + i * es)
            if kind != 0 or src != 0:
                raise VendorError("unexpected extent type")
            if n:
                ranges.append((target * 512, (target + n) * 512))
        found = []
        for i in range(pc):
            p = hs + po + i * ps
            if m[p:p + 36].split(b"\0")[0] == b"vendor_a":
                first, num = struct.unpack_from("<II", m, p + 40)
                if num != 1:
                    raise VendorError("vendor_a has several extents")
                found.append(hs + eo + first * es)
        if len(found) != 1:
            raise VendorError("vendor_a not found")
        records.append((pos, m, hs, found[0]))
    return records, ranges, block

def repair(f, base):
    """Rewrites metadata copies left half written by a power cut; every other reader wants whole ones."""
    for pos, m, _, _ in _metadata(f, base)[0]:
        if _read(f, pos, len(m)) != m:
            f.seek(pos); f.write(m)
            _sync(f)

def extent(f, base):
    """(offset in super, length) of vendor_a in the primary metadata."""
    records, _, _ = _metadata(f, base)
    pos, m, hs, ep = records[0]
    n, _, target, _ = struct.unpack_from("<QIQI", m, ep)
    return target * 512, n * 512

def read_stock(f, base, out_path, pin=pins.GOOGLEBOOK["stock_vendor"]):
    """Copies Google's vendor_a EROFS to out_path. It stays where Google's image has it, also after
    ours is in use, and is checked against the pinned hash."""
    h, done, size = hashlib.sha256(), 0, pin["size"]
    with open(out_path, "wb") as o:
        while done < size:
            b = _read(f, base + pin["offset"] + done, min(ALIGN * 8, size - done))
            if not b:
                break
            h.update(b); o.write(b)
            done += len(b)
    if h.hexdigest() != pin["sha256"]:
        raise VendorError("Google's original driver files on the disk are damaged. Remove Android and install it again.")
    return size

def _free_place(ranges, super_size, length):
    """Lowest aligned gap of `length` bytes that touches none of `ranges`."""
    start = 0
    for s, e in sorted(ranges):
        if start + length <= s:
            return start
        start = max(start, -(-e // ALIGN) * ALIGN)
    if start + length > super_size:
        raise VendorError("no room for vendor in super")
    return start

def write(f, base, super_size, vendor_path, before_switch=None, pin=pins.GOOGLEBOOK["stock_vendor"]):
    """Writes the rebuilt vendor to unused space, then points every metadata copy at it. Google's
    vendor_a and the one in use are not touched, so until the switch nothing changes for Android,
    and an interrupted run can simply be repeated. before_switch runs once the data is safe on disk."""
    data = open(vendor_path, "rb").read()
    records, ranges, block = _metadata(f, base)
    length = -(-len(data) // block) * block
    # liblp's own reserved head (geometry + metadata) and Google's vendor_a are never free.
    keep = [(0, min(s for s, _ in ranges)), (pin["offset"], pin["offset"] + pin["extent"])]
    start = _free_place(ranges + keep, super_size, length)
    padded = data + bytes(-(-length // BLOCK) * BLOCK - len(data))
    for i in range(0, len(padded), ALIGN * 8):
        f.seek(base + start + i)
        f.write(padded[i:i + ALIGN * 8])
    _sync(f)
    if _read(f, base + start, len(data)) != data:
        raise VendorError("vendor read-back differs")
    if before_switch:
        before_switch()
    for pos, m, hs, ep in records:
        struct.pack_into("<QIQI", m, ep, length // 512, 0, start // 512, 0)
        m[48:80] = hashlib.sha256(m[hs:hs + u32(m, 44)]).digest()
        m[12:44] = bytes(32)
        m[12:44] = hashlib.sha256(m[:hs]).digest()
        f.seek(pos)
        f.write(m)
        _sync(f)
        if _read(f, pos, len(m)) != m:
            raise VendorError("metadata read-back differs")
    _metadata(f, base)     # checksums verify again
    return {"vendor_offset": start, "vendor_bytes": length}

def _sync(f):
    """Everything so far is on the disk itself, not in its cache (Mac disks need F_FULLFSYNC)."""
    try:
        fcntl.fcntl(f.fileno(), getattr(fcntl, "F_FULLFSYNC", 51))
    except OSError:
        os.fsync(f.fileno())
