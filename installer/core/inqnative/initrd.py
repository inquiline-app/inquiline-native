# SPDX-License-Identifier: MIT
"""The native Android ramdisk, built on the user's Mac.

Google's first-stage ramdisks (vendor_boot "platform" ramdisk + init_boot ramdisk, read from the
partitions already on disk), with our changes:
  - no Qualcomm kernel modules: our kernel has every driver built in,
  - vendor is mounted without its stock AVB hash (it is the rebuilt one),
  - this Mac's own firmware (the drivers start before /vendor is mounted),
  - /inqinit (our inqpart) runs first: on first boot it turns the Android area into named
    partitions, then starts Android's /init.
"""
import gzip, stat, struct, subprocess
from pathlib import PurePosixPath

u32 = lambda b, o: struct.unpack_from("<I", b, o)[0]
align = lambda n, p: (n + p - 1) // p * p

def cpio_read(data):
    pos, out = 0, {}
    while pos + 110 <= len(data):
        while pos < len(data) and data[pos] == 0:
            pos += 1
        if pos + 110 > len(data):
            break
        if data[pos:pos + 6] not in (b"070701", b"070702"):
            raise ValueError("bad cpio")
        f = [int(data[pos + 6 + i * 8:pos + 14 + i * 8], 16) for i in range(13)]
        name = data[pos + 110:pos + 110 + f[11] - 1].decode()
        start = (pos + 110 + f[11] + 3) & ~3
        blob = data[start:start + f[6]]
        pos = (start + f[6] + 3) & ~3
        if name != "TRAILER!!!":
            out[name] = (f[1], blob)
    return out

def cpio_write(entries):
    out = []
    for i, (name, (mode, data)) in enumerate([*entries.items(), ("TRAILER!!!", (stat.S_IFREG, b""))]):
        n = name.encode() + b"\0"
        fields = [300000 + i, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(n), 0]
        h = b"070701" + b"".join(f"{v:08x}".encode() for v in fields) + n
        h += b"\0" * (-len(h) % 4)
        out.append(h + data + b"\0" * (-len(data) % 4))
    return b"".join(out)

def _unpack(blob, lz4):
    if blob.startswith(b"\x1f\x8b"):
        return gzip.decompress(blob)
    return subprocess.run([lz4, "-d", "-c"], input=blob, capture_output=True, check=True).stdout

def ramdisks(init_boot, vendor_boot, lz4):
    """Google's two first-stage ramdisks as cpio entry dicts (vendor platform first)."""
    if init_boot[:8] != b"ANDROID!" or u32(init_boot, 40) != 4:
        raise ValueError("init_boot is not a v4 boot image")
    i = 4096 + align(u32(init_boot, 8), 4096)
    init = _unpack(init_boot[i:i + u32(init_boot, 12)], lz4)
    v = vendor_boot
    if v[:8] != b"VNDRBOOT" or u32(v, 8) != 4:
        raise ValueError("vendor_boot is not v4")
    page, vs, hs, dtb = u32(v, 12), u32(v, 24), u32(v, 2096), u32(v, 2100)
    ts, count, es, _ = struct.unpack_from("<IIII", v, 2112)
    start = align(hs, page)
    table = start + align(vs, page) + align(dtb, page)
    plat = None
    for j in range(count):
        e = v[table + j * es: table + (j + 1) * es]
        size, off, kind = struct.unpack_from("<III", e)
        name = e[12:44].split(b"\0")[0].decode()
        if name in ("", "platform"):
            plat = v[start + off:start + off + size]
            break
    if plat is None:
        raise ValueError("no platform ramdisk in vendor_boot")
    entries = cpio_read(_unpack(plat, lz4))
    entries.update(cpio_read(init))
    return entries

def build(init_boot, vendor_boot, fw, regdb, inqinit, lz4):
    """fw: {linux firmware name: bytes}, this Mac's own files; regdb: {name: bytes}, the files for every Mac (wireless-regdb, video decoder)."""
    e = ramdisks(init_boot, vendor_boot, lz4)
    for k in [k for k in e if k.startswith("lib/modules/") and k.endswith(".ko")]:
        del e[k]
    e.pop("lib/modules/modules.blocklist", None)
    reg = stat.S_IFREG | 0o644
    for n, b in [("modules.load", b"\n"), ("modules.load.recovery", b"\n"), ("modules.dep", b""),
                 ("modules.alias", b""), ("modules.softdep", b""), ("modules.options", b"")]:
        e["lib/modules/" + n] = (reg, b)
    k = "first_stage_ramdisk/fstab.android-desktop"
    mode, b = e[k]
    lines = [l.replace(",avb=vbmeta", "") if l.startswith("vendor ") else l for l in b.decode().splitlines()]
    e[k] = (mode, ("\n".join(lines) + "\n").encode())
    d = stat.S_IFDIR | 0o755
    e["lib/firmware"] = (d, b"")
    for name, data in sorted({**fw, **regdb}.items()):
        for p in reversed(PurePosixPath(name).parents[:-1]):
            e.setdefault(f"lib/firmware/{p}", (d, b""))
        e["lib/firmware/" + name] = (reg, data)
    e["inqinit"] = (stat.S_IFREG | 0o755, inqinit)
    raw = cpio_write(e)
    return subprocess.run([lz4, "-l", "-c"], input=raw, capture_output=True, check=True).stdout
