# SPDX-License-Identifier: MIT
"""What the kernel's own device tree says about this Mac, so that nothing here needs a list of Macs."""
import os, struct, tempfile
from pathlib import Path

class NoDeviceTree(Exception):
    pass

def of(boot_bin, board):
    """This board's compiled device tree out of Aura's payload."""
    b, i = Path(boot_bin).read_bytes(), 0
    want = b"apple," + board.encode() + b"\0"
    while (i := b.find(b"\xd0\x0d\xfe\xed", i)) >= 0:
        size, off = struct.unpack(">II", b[i + 4:i + 12])
        blob = b[i:i + size]
        k = blob.find(b"apple,", off) if 40 < off < size == len(blob) else -1
        if k >= 0 and blob[k:k + len(want)] == want:      # the first "compatible" is the root's
            return blob
        i += 4
    raise NoDeviceTree(f"no device tree for {board}")

def processors(blob, unpack):
    """{"little": [one of its processors, [kHz, slowest first], top kHz], "big": ...}: the slowest and the
    fastest kind of core with all their speeds, and the top one every core can hold together (the faster
    ones are the boost speeds, for when few cores are busy). unpack: wiring._fdt_to_dir."""
    cells = lambda p: struct.unpack(f">{os.path.getsize(p) // 4}I", p.read_bytes())
    with tempfile.TemporaryDirectory(prefix="inq-dt-") as t:
        root = Path(t) / "dt"
        root.mkdir()
        unpack(blob, str(root))
        tables = {}
        for d in root.iterdir():
            if d.is_dir() and (d / "phandle").exists() and (d / "compatible").exists() and b"operating-points-v2" in (d / "compatible").read_bytes():
                speeds = sorted((int.from_bytes((o / "opp-hz").read_bytes(), "big") // 1000, (o / "turbo-mode").exists())
                                for o in d.iterdir() if (o / "opp-hz").exists())
                held = [s for s, boost in speeds if not boost]
                if held:
                    tables[cells(d / "phandle")[0]] = [[s for s, _ in speeds], held[-1]]
        cpus = [c for c in (root / "cpus").iterdir() if (c / "operating-points-v2").exists()]
        cpus.sort(key=lambda c: cells(c / "reg"))
        # Linux numbers the core it starts on 0 and the others in this order, so core n here is n or n + 1 there. Some
        # chips start on a fast core (M4), others on a slow one: the second core of a group is in it either way.
        of = [cells(c / "operating-points-v2")[0] for c in cpus]
        kinds = {}
        for n, table in enumerate(of):
            if tables.get(table) and table not in kinds:
                kinds[table] = [n + 1 if of[n + 1:n + 2] == [table] else n, *tables[table]]
    if not kinds:
        raise NoDeviceTree("no processor speeds")
    order = sorted(kinds.values(), key=lambda k: (k[2], -k[0]))
    return {"little": order[0], "big": order[-1]}

def motion(blob, unpack):
    """Whether the always-on processor's node lists motion sensors (its light sensor alone does not count)."""
    with tempfile.TemporaryDirectory(prefix="inq-dt-") as t:
        root = Path(t) / "dt"
        root.mkdir()
        unpack(blob, str(root))
        return any((d.parent / "gyro").is_dir() and b"-aop\0" in (d.parent / "compatible").read_bytes()
                   for d in root.rglob("accel") if d.is_dir() and (d.parent / "compatible").exists())

def heat(blob, unpack):
    """{"zones": the kernel's thermal zones that measure the chip, "limit": the temperature in Celsius at which the
    kernel starts to slow it down, or None}: one zone for the whole chip where the SMC reports that, or one per core."""
    num = lambda p: int.from_bytes(p.read_bytes(), "big")
    with tempfile.TemporaryDirectory(prefix="inq-dt-") as t:
        root = Path(t) / "dt"
        root.mkdir()
        unpack(blob, str(root))
        for keys in root.rglob("apple,soc-die-keys"):
            limit = keys.parent / "apple,soc-die-passive-millicelsius"
            return {"zones": ["macsmc_soc_die"], "limit": num(limit) / 1000 if limit.exists() else None}
        zones, limits = [], []
        for z in sorted((root / "thermal-zones").glob("cpu*")):
            zones.append(z.name[:19])      # the kernel's names end there
            limits += [max(num(x / "temperature") for x in trips) / 1000 for trips in
                       [[x for x in z.glob("trips/*") if (x / "type").exists() and (x / "type").read_bytes() == b"passive\0"]] if trips]
        return {"zones": zones, "limit": min(limits) if limits else None}
