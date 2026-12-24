# SPDX-License-Identifier: MIT
"""Assemble step: turn Google's super, already on disk, into ours.

Only vendor_a differs from Google's image. It is rebuilt here, on the user's Mac, from
  - Google's stock vendor_a (read back from the disk),
  - the vendor kit in the app (our own files and AOSP builds; gb/kit.sh makes it),
  - the SELinux policy compiled here from Google's CIL plus ours (sepolicy.py),
  - Apple firmware collected here from this Mac's own Apple files (firmware.py),
with the same script ASUS uses (kit/ws/scripts/make_mica_security_port.py, installer mode),
then written back into super (vendor.py). Nothing of Google's or Apple's ships in the app.
"""
import fnmatch, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from . import events, firmware, sepolicy, vendor

FLAGS = ["--audio", "--vm-compat", "--locksettings", "--quiet-absent-hardware",
         "--graphics", "--venus", "--vulkan-desktop"]

# Where each Mac's firmware goes in the kit's guest folder (the vendor script's inputs).
DEVICES = {
    "j415ap": {
        "gbnet/firmware/brcmfmac4387c2-pcie.apple,snake.bin": "brcm/brcmfmac4387c2-pcie.apple,snake.bin",
        "gbnet/firmware/brcmfmac4387c2-pcie.apple,snake.clm_blob": "brcm/brcmfmac4387c2-pcie.apple,snake.clm_blob",
        "gbnet/firmware/brcmfmac4387c2-pcie.apple,snake.txcap_blob": "brcm/brcmfmac4387c2-pcie.apple,snake.txcap_blob",
        "gbnet/firmware/brcmfmac4387c2-pcie.apple,snake.txt": "brcm/brcmfmac4387c2-pcie.apple,snake.txt",
        "gbhci/firmware/brcmbt4387c2-apple,snake-u.bin": "brcm/brcmbt4387c2-apple,snake-u.bin",
        "gbhci/firmware/brcmbt4387c2-apple,snake-u.ptb": "brcm/brcmbt4387c2-apple,snake-u.ptb",
        "apple/tpmtfw-j415.bin": "apple/tpmtfw-j415.bin",
        "apple/aop-als-cal.bin": "apple/aop-als-cal.bin",
        "apple/isp_1921_01XX.dat": "apple/isp_1921_01XX.dat",
    },
    # MacBook Air (M1): BCM4378. A name with * takes every match: modules differ by maker.
    "j313ap": {
        "gbnet/firmware/": "brcm/brcmfmac4378*-pcie.apple,shikoku*",
        "gbhci/firmware/": "brcm/brcmbt4378*-apple,shikoku*",
        "apple/aop-als-cal.bin": "apple/aop-als-cal.bin",
        "apple/isp_1820_01XX.dat": "apple/isp_1820_01XX.dat",
        "apple/isp_1822_02XX.dat": "apple/isp_1822_02XX.dat",
    },
}

def device_files(device_class, fw):
    """{place in the kit's guest folder: linux name} for this Mac's firmware in fw."""
    if device_class not in DEVICES:
        raise AssembleError(f"unsupported Mac: {device_class}")
    out = {}
    for dest, name in DEVICES[device_class].items():
        found = sorted(fnmatch.filter(fw, name)) if "*" in name else [name] if name in fw else []
        if not found:
            raise AssembleError(f"firmware missing: {name}")
        for n in found:
            out[dest + n.split("/")[-1] if dest.endswith("/") else dest] = n
    return out

class AssembleError(Exception):
    pass

def build_vendor(kit, tools, python, stock_vendor, fw, device_class, work, super_src, super_base, als_dir=None):
    """Builds vendor.erofs in work/out from the stock vendor. fw: {linux name: bytes}."""
    kit, tools, work = Path(kit), Path(tools), Path(work)
    files = device_files(device_class, fw)
    events.step("policy")
    sepolicy.build(super_src, tools, kit / "device/inquiline.cil", work / "sepolicy", base=super_base, vendor=stock_vendor)
    # The kit is read-only (app bundle): a clone of its guest folder takes this Mac's firmware.
    guest = work / "guest"
    subprocess.run(["cp", "-cR", str(kit / "guest"), str(guest)], check=True)
    apple = work / "apple"
    apple.mkdir()
    for dest, name in files.items():
        p = (apple / dest.removeprefix("apple/")) if dest.startswith("apple/") else guest / dest
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(fw[name])
    events.step("vendor")
    env = {"PATH": f"{tools}:/usr/bin:/bin", "GOOGLEBOOK_GUEST_DIR": str(guest),
           "GOOGLEBOOK_APPLE_FIRMWARE": str(apple), "INQUILINE_SEPOLICY": str(work / "sepolicy"),
           "INQ_DEVICE": device_class.removesuffix("ap"), "INQ_VENDOR": str(stock_vendor), "INQ_OUT": str(work / "out"), "INQ_TOOLS": str(tools)}
    r = subprocess.run([str(python), "-B", str(kit / "ws/scripts/make_mica_security_port.py"), "installer", *FLAGS],
                       env=env, capture_output=True, text=True)
    if r.returncode:
        raise AssembleError("vendor build failed: " + (r.stderr or r.stdout)[-600:])
    return work / "out" / "vendor.erofs"

def run(dev_path, super_base, super_size, kit, tools, apple_dir, device_class, pkg_dir, als_dir=None, block_dev=None):
    """dev_path: the Android area (raw device) or an image; super at super_base.
    pkg_dir receives Asahi's vendorfw package for the ESP. block_dev: the buffered twin of a raw
    device, for the EROFS reader (raw devices refuse unaligned reads)."""
    with tempfile.TemporaryDirectory(prefix="inq-assemble-") as work:
        work = Path(work)
        events.step("firmware")
        fw = firmware.collect(apple_dir, device_class, pkg_dir, als_dir=als_dir)
        with open(dev_path, "r+b", buffering=0) as f:
            stock = work / "vendor_a.erofs"
            vendor.read_stock(f, super_base, stock)
            built = build_vendor(kit, tools, sys.executable, stock, fw, device_class, work, block_dev or dev_path, super_base, als_dir)
            events.step("write-vendor")
            return vendor.write(f, super_base, super_size, built)
