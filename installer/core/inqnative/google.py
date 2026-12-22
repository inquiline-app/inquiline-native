# SPDX-License-Identifier: MIT
"""Google image helpers: read its partition table without downloading it, stream it to disk."""
import urllib.request, zlib, struct
from . import gpt, pins, stream

def remote_gpt(pin=pins.GOOGLEBOOK):
    """Inflates just the start of the remote zip to read the raw image's GPT (a few MB of download)."""
    req = urllib.request.Request(pin["url"], headers={"Range": "bytes=0-4194303", "User-Agent": "inquiline-native"})
    data = urllib.request.urlopen(req, timeout=60).read()
    fl, el = struct.unpack_from("<HH", data, 26)
    head = zlib.decompressobj(-15).decompress(data[30 + fl + el:])
    return gpt.parse(lambda o, n: head[o:o + n])[1]

def stream_to(targets_by_name, writer_for, src=None, pin=pins.GOOGLEBOOK, capture=None):
    """Streams the image; for each raw partition in targets_by_name calls writer_for(target)
    -> RangeWriter. capture: optional list of extra RangeWriters (raw offsets), e.g. a sparse mirror."""
    src = src or stream.HttpSource(pin["url"], pin["zip_size"])
    writers = list(capture or [])
    for t in targets_by_name.values():
        if t.raw_offset is not None:
            writers.append(writer_for(t))
    def on_raw(off, data):
        for w in writers:
            w.feed(off, data)
    stream.stream_zip_entry(src, pin, on_raw)
    for w in writers:
        w.close()
    return writers
