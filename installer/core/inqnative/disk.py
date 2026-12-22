# SPDX-License-Identifier: MIT
"""macOS-side partitioning, built on the Asahi installer's DiskUtil (diskutil wrapper).

Order on disk after install (dual boot):
  [iBootSystemContainer][macOS APFS][stub APFS 2.5 GB][ESP][Android _a partitions...][userdata][RecoveryOSContainer]
diskutil cannot name partitions it creates as %noformat%, so names are applied later:
directly here for disk images (tests), by the boot loader on first boot for real disks.
"""
import json, logging, os, subprocess
from . import events, gpt, layout
from .asahi_path import diskutil as adu, util as autil

ALIGN = 1 << 20

def dutil():
    d = adu.DiskUtil(); d.get_info(); return d

MIN_FREE_MACOS = 20 * 10**9       # the app's rule (MacSpace.macHeadroom): macOS keeps 20 GB free

def macos_min_size(d, part):
    """Smallest size we let the macOS container shrink to (Asahi's rule)."""
    info = d.get_partition_info(part, refresh_apfs=True)
    used = info.size - info.container["CapacityFree"]
    lim = d.get_resize_limits(part)
    return autil.align_up(max(used + MIN_FREE_MACOS, lim["MinimumSizePreferred"]), ALIGN)

def shrink_container(d, part, new_size):
    """Shrink the APFS container `part` (e.g. disk0s2) to new_size bytes."""
    new_size = autil.align_down(new_size, ALIGN)
    if new_size < macos_min_size(d, part):
        raise ValueError(f"macOS needs at least {macos_min_size(d, part)} bytes")
    events.step("resize", container=part, size=new_size)
    d.resizeContainer(part, new_size)
    d.get_list()

def add_partitions(d, after, targets):
    """Adds [(name, type_guid, size)] one after another following partition `after`.
    Returns [{name, dev, uuid, offset, size}] in disk order."""
    created = []
    for name, tg, size in targets:
        info = d.addPartition(after, f"%{tg}%", "%noformat%", size)
        created.append({"name": name, "dev": info.name, "uuid": info.uuid.upper(),
                        "offset": info.offset, "size": info.size, "type": tg})
        after = info.name
    return created

def index_of(dev):
    return int(dev.rsplit("s", 1)[1])

def format_esp(dev, label="INQNATIVE"):
    subprocess.run(["newfs_msdos", "-F", "32", "-v", label, f"/dev/r{dev}"], check=True, stdout=subprocess.PIPE)
