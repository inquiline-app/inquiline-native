# SPDX-License-Identifier: MIT
"""The startup file for one Mac out of the common one.

boot.bin holds Aurora's Aura, the device trees of every Mac and Aurora's U-Boot, one behind the other.
The newest Macs load only a limited size at that point, so each Mac gets the same file with just its own
trees, as Aurora's release tools make them.
"""
import re, struct

MAGIC = b"\xd0\x0d\xfe\xed"

def tree_compatible(blob):
    """The root node's compatible strings of a device tree."""
    _, total, struct_at, strings_at = struct.unpack_from(">4I", blob)
    at = struct_at + 8                                   # FDT_BEGIN_NODE and the root's empty name
    while True:
        token, = struct.unpack_from(">I", blob, at)
        at += 4
        if token == 4:
            continue
        if token != 3:
            return []
        size, name = struct.unpack_from(">II", blob, at)
        at += 8
        if blob[strings_at + name:].startswith(b"compatible\0"):
            return [v.decode() for v in blob[at:at + size].split(b"\0") if v]
        at = (at + size + 3) & ~3

def split(data):
    """(Aura, {board: its trees}, U-Boot)"""
    start = data.find(MAGIC)
    while start >= 0:                                    # Aura itself contains the magic too
        at, trees = start, {}
        try:
            while data[at:at + 4] == MAGIC:
                size, = struct.unpack_from(">I", data, at + 4)
                blob = data[at:at + size]
                if size < 40 or len(blob) != size:
                    raise ValueError
                names = tree_compatible(blob)
                found = names and re.fullmatch(r"apple,([jk][0-9]+[a-z]*)", names[0])
                if found:
                    trees[found[1]] = trees.get(found[1], b"") + blob
                at += size
            if trees and data[at:at + 3] == b"\x1f\x8b\x08":
                return data[:start], trees, data[at:]
        except (ValueError, struct.error, IndexError):
            pass
        start = data.find(MAGIC, start + 1)
    raise ValueError("startup file has no device trees")

def for_board(data, device_class):
    """device_class: this Mac's hw.target, e.g. j415ap. The common file if it has no trees of its own."""
    board = device_class.lower().removesuffix("ap")
    aura, trees, uboot = split(data)
    return aura + trees[board] + uboot if board in trees else data

def chip(tree):
    """The chip a board's tree names (apple,t8132 -> 0x8132)."""
    for v in tree_compatible(tree):
        m = re.fullmatch(r"apple,t([0-9a-f]{4})", v)
        if m:
            return int(m[1], 16)
