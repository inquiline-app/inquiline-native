# SPDX-License-Identifier: MIT
"""Apple firmware for Android, taken from this Mac's own Apple files. Nothing of Apple's ships.

Same collection as the Asahi installer (stub.py collect_firmware, vendored MIT modules in
../asahi/asahi_firmware): Wi-Fi and Bluetooth from the macOS recovery ramdisk (BaseSystem),
trackpad firmware from the FUD Multitouch image, ISP and kernel firmware, and the ambient light
calibration from this Mac's own IORegistry. The input is the folder the app filled from
Apple's restore image (AppleFiles.swift): IPSW paths kept as they are.
"""
import logging, os, plistlib, subprocess, tempfile
from pathlib import Path
from . import asahi_path  # noqa: F401  (puts the vendored Asahi modules on sys.path)
from asahi_firmware.core import FWPackage
from asahi_firmware.wifi import WiFiFWCollection
from asahi_firmware.bluetooth import BluetoothFWCollection
from asahi_firmware.multitouch import MultitouchFWCollection
from asahi_firmware.isp import ISPFWCollection
from asahi_firmware.kernel import KernelFWCollection
from asahi_firmware.als import AlsFWCollection

class FirmwareError(Exception):
    pass

def identity(apple_dir, device_class):
    """The Erase/macOS Customer build identity of this Mac's device class."""
    m = plistlib.loads((Path(apple_dir) / "BuildManifest.plist").read_bytes())
    for i in m["BuildIdentities"]:
        info = i["Info"]
        if (info.get("DeviceClass") == device_class and info.get("RestoreBehavior") == "Erase"
                and info.get("Variant") == "macOS Customer"):
            return i
    raise FirmwareError(f"no build identity for {device_class}")

def collect(apple_dir, device_class, pkg_dir, als_dir=None):
    """Collects every firmware file. Writes Asahi's vendorfw package (firmware.cpio/.tar) to
    pkg_dir and returns {name: bytes}, names as Linux asks for them (brcm/..., apple/...).
    als_dir: a folder with apple/aop-als-cal.bin instead of this Mac's IORegistry (tests)."""
    apple_dir = Path(apple_dir)
    ident = identity(apple_dir, device_class)
    files = {}
    pkg_dir = Path(pkg_dir)
    pkg_dir.mkdir(parents=True, exist_ok=True)
    pkg = FWPackage(str(pkg_dir))

    def add(collection):
        for name, fw in sorted(collection.files()):
            pkg.add_file(name, fw)
            files[name] = fw.data

    with tempfile.TemporaryDirectory(prefix="inq-fw-") as t:
        t = Path(t)
        # FUD firmware links, laid out the way MultitouchFWCollection expects (fud/<machine>/<key>.im4p).
        fud = t / "fud" / device_class[:-2]
        fud.mkdir(parents=True)
        kernel = None
        for key, val in ident["Manifest"].items():
            path = val.get("Info", {}).get("Path", "")
            if path.startswith("kernelcache.") and kernel is None:
                kernel = apple_dir / path
            if (val["Info"].get("IsFUDFirmware") and not val["Info"].get("IsLoadedByiBoot")
                    and not val["Info"].get("IsLoadedByiBootStage1") and path.endswith(".im4p")):
                if not (apple_dir / path).exists():
                    raise FirmwareError(f"missing {path}")
                os.symlink(apple_dir / path, fud / f"{key}.im4p")
        base = apple_dir / ident["Manifest"]["BaseSystem"]["Info"]["Path"]
        mnt = t / "recovery"
        mnt.mkdir()
        subprocess.run(["hdiutil", "attach", "-quiet", "-readonly", "-nobrowse", "-noverify",
                        "-mountpoint", str(mnt), str(base)], check=True)
        try:
            # The BaseSystem image holds the recovery ramdisk's system; firmware sits under usr/.
            root = mnt
            add(WiFiFWCollection(str(root / "usr/share/firmware/wifi") + "/"))
            add(BluetoothFWCollection(str(root / "usr/share/firmware/bluetooth") + "/"))
            add(ISPFWCollection(str(root / "usr/sbin") + "/"))
        finally:
            subprocess.run(["hdiutil", "detach", "-quiet", str(mnt)])
        add(MultitouchFWCollection(str(t / "fud")))
        if kernel is None or not kernel.exists():
            raise FirmwareError("missing kernelcache")
        add(KernelFWCollection(str(kernel)))
        add(AlsFWCollection(str(als_dir)) if als_dir else AlsFWCollection())
    pkg.close()
    return files
