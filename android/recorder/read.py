# SPDX-License-Identifier: MIT
"""What inq-recorder and inqinit left in recovery_a, as text. python3 read.py FILE"""
import struct, sys, zlib
FIRST, SEG, HEAD = 8 << 20, 256 << 10, 4096

def segments(b, book=""):
    """[(number, start of the run, text)], oldest first; a damaged one is left out. book: "" is Android and the kernel."""
    out = []
    for o in range(FIRST, len(b) - SEG + 1, SEG):
        magic, seq, run, n, crc = struct.unpack_from("<8sQQII", b, o)
        z = b[o + HEAD:o + HEAD + n]
        name = b[o + 32:o + 56].split(b"\0")[0].decode() if magic == b"INQDET01" else ""
        if magic == (b"INQDET01" if book else b"INQSEG01") and name == book and n <= SEG - HEAD and zlib.crc32(z) == crc:
            out.append((seq, run, zlib.decompressobj().decompress(z)))
    return sorted(out)

if __name__ == "__main__":
    s = segments(open(sys.argv[1], "rb").read()); run = None
    for seq, r, text in s:
        if r != run:
            run = r; print(f"--- start {r} (segment {seq})")
        sys.stdout.write(text.decode("utf-8", "replace"))
