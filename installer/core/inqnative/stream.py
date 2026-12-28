# SPDX-License-Identifier: MIT
"""Streams Google's recovery image straight from dl.google.com into partitions.

The zip holds one deflated raw disk image (GPT, 512-byte sectors). We inflate it on the fly,
check both pinned SHA-256s, and hand each chunk to sinks keyed by raw offset, so the
user's Mac never stores the 7.6 GB zip or the 18 GB raw image. A dropped connection
resumes with an HTTP Range request into the same inflater.
"""
import hashlib, struct, time, urllib.request, zlib
from . import events, net

CHUNK = 1 << 20

class HttpSource:
    def __init__(self, url, size):
        self.url, self.size, self.pos, self.resp = url, size, 0, None
    def _open(self):
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-", "User-Agent": "inquiline-native"})
        self.resp = net.urlopen(req, timeout=60)
        if self.pos and self.resp.status != 206:
            raise IOError("server ignored Range request")
    def read(self, n):
        for attempt in range(8):
            try:
                if self.resp is None:
                    self._open()
                b = self.resp.read(n)
                if not b and self.pos < self.size:
                    raise IOError("connection closed early")
                self.pos += len(b)
                return b
            except (OSError, IOError) as e:
                self.resp = None
                events.emit("retry", what="download", attempt=attempt + 1, error=str(e))
                time.sleep(min(30, 2 ** attempt))
        raise IOError("download failed after retries")

class FileSource:
    def __init__(self, path):
        self.f = open(path, "rb"); self.size = self.f.seek(0, 2); self.f.seek(0); self.pos = 0
    def read(self, n):
        b = self.f.read(n); self.pos += len(b); return b

def stream_zip_entry(src, pin, on_raw, quiet=False):
    """Reads the single-entry zip from src, calls on_raw(offset, bytes) for the inflated data."""
    zh = hashlib.sha256(); rh = hashlib.sha256()
    hdr = src.read(30); zh.update(hdr)
    sig, ver, flag, meth, _, _, crc, cs, us, fl, el = struct.unpack("<IHHHHHIIIHH", hdr)
    if sig != 0x04034B50 or meth != 8:
        raise ValueError("unexpected zip layout")
    rest = src.read(fl + el); zh.update(rest)
    if rest[:fl].decode() != pin["raw_name"]:
        raise ValueError("unexpected file in zip")
    d = zlib.decompressobj(-15); out = 0; tail = b""
    while not d.eof:
        b = src.read(CHUNK)
        if not b:
            raise IOError("zip ended early")
        zh.update(b)
        data = d.decompress(b)
        if data:
            rh.update(data); on_raw(out, data); out += len(data)
        if not quiet:
            events.progress("download", src.pos, pin["zip_size"])
        if d.eof:
            tail = d.unused_data
    data = d.flush()
    if data:
        rh.update(data); on_raw(out, data); out += len(data)
    while src.pos < pin["zip_size"]:     # data descriptor + central directory
        b = src.read(min(CHUNK, pin["zip_size"] - src.pos)); zh.update(b)
    if out != pin["raw_size"]:
        raise ValueError(f"raw image size {out} != {pin['raw_size']}")
    if zh.hexdigest() != pin["zip_sha256"]:
        raise ValueError("zip checksum mismatch")
    if rh.hexdigest() != pin["raw_sha256"]:
        raise ValueError("raw image checksum mismatch")
    if not quiet:
        events.progress("download", pin["zip_size"], pin["zip_size"])
    return True

class RangeWriter:
    """Writes the parts of the raw stream that fall into [src_off, src_off+length) to
    dest at dest_off, in aligned blocks (raw disk devices need whole 4 KiB writes).
    skip_zero: leave all-zero blocks unwritten (only for targets known to be zero, like a fresh sparse file)."""
    BLOCK = 1 << 20
    def __init__(self, dest, dest_off, src_off, length, skip_zero=False):
        self.f = dest if hasattr(dest, "write") else open(dest, "r+b", buffering=0)
        self.dest_off, self.src_off, self.length, self.skip_zero = dest_off, src_off, length, skip_zero
        self.buf = bytearray(); self.bufpos = 0; self.written = 0
    def feed(self, off, data):
        a = max(off, self.src_off); b = min(off + len(data), self.src_off + self.length)
        if a >= b:
            return
        if not self.buf:
            self.bufpos = a - self.src_off
        self.buf += data[a - off:b - off]
        while len(self.buf) >= self.BLOCK:
            self._flush(self.BLOCK)
    def _flush(self, n):
        blk = bytes(self.buf[:n]); del self.buf[:n]
        if not (self.skip_zero and not any(blk)):
            self.f.seek(self.dest_off + self.bufpos); self.f.write(blk); self.written += len(blk)
        self.bufpos += n
    def close(self):
        if self.buf:
            n = len(self.buf); pad = (-n) % 4096
            self.buf += bytes(pad); self._flush(len(self.buf))
