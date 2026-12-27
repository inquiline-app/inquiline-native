# SPDX-License-Identifier: MIT
"""What diskutil tells about the disk. Dividing it is the work of Aurora's installer."""
import plistlib, subprocess

def query(*a):
    return plistlib.loads(subprocess.run(["diskutil", *a], capture_output=True, check=True).stdout)

def mount(dev):
    """Mounts a partition and returns the folder."""
    subprocess.run(["diskutil", "mount", dev], check=True, stdout=subprocess.DEVNULL)
    return query("info", "-plist", dev)["MountPoint"]

def unmount(dev):
    subprocess.run(["diskutil", "unmount", dev], stdout=subprocess.DEVNULL)

def internal():
    """The disk macOS runs from, e.g. disk0."""
    store = query("info", "-plist", "/")["APFSPhysicalStores"][0]["APFSPhysicalStore"]
    return query("info", "-plist", store)["ParentWholeDisk"]
