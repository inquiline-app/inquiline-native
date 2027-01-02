# SPDX-License-Identifier: MIT
"""Assemble step: turn Google's super, already on disk, into ours.

Only vendor_a differs from Google's image. It is rebuilt here, on the user's Mac, from
  - Google's stock vendor_a (read back from the disk),
  - the vendor kit in the app (our own files and AOSP builds; gb/kit.sh makes it),
  - the SELinux policy compiled here from Google's CIL plus ours (sepolicy.py),
  - this Mac's Apple firmware, which Aurora's installer gathered onto the EFI partition,
by kit/ws/scripts/make_mica_security_port.py,
then written back into super (vendor.py). Nothing of Google's or Apple's ships in the app.
"""
import json, re, subprocess
from pathlib import Path
from . import devicetree, events, sepolicy, speaker, stage2

def device():
    """This Mac's board, e.g. "j415"."""
    return subprocess.run(["sysctl", "-n", "hw.target"], capture_output=True, text=True, check=True).stdout.strip().lower().removesuffix("ap")

def chip():
    """This Mac's chip, e.g. "M2"."""
    return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, check=True).stdout.strip().removeprefix("Apple ")

def battery():
    """Whether this Mac runs on a battery. Macs without one still list the battery's driver, marked as not installed."""
    out = subprocess.run(["ioreg", "-rc", "AppleSmartBattery", "-w0"], capture_output=True, text=True, errors="replace").stdout
    return '"BatteryInstalled" = Yes' in out

def starts_fast():
    """Whether this Mac starts on a big core, as M4 and later do. Linux then numbers that core's group first."""
    out = subprocess.run(["ioreg", "-p", "IODeviceTree", "-r", "-n", "cpus", "-l", "-w0"], capture_output=True, text=True, errors="replace").stdout
    cores = [(re.search(r'"cluster-type" = <"(\w)">', c), '"state" = <"running">' in c) for c in re.split(r"\+-o cpu\d+@", out)[1:]]
    kinds = [(k[1], on) for k, on in cores if k]
    return any(on and k != kinds[0][0] for k, on in kinds)

def power_profile(kit, dt):
    """The name of this Mac's file in guest/overlay/power, or "": none is needed without a battery."""
    name = f"t{stage2.chip(dt) or 0:04x}" + ("-fast" if starts_fast() else "")
    return name if battery() and (Path(kit) / "guest/overlay/power" / (name + ".apk")).exists() else ""

def wifi_board():
    """This Mac's radio module ("snake"), as Apple's device tree names it."""
    out = subprocess.run(["ioreg", "-p", "IODeviceTree", "-l", "-w0"], capture_output=True, text=True, errors="replace").stdout
    names = set(re.findall(r'"module-instance" = <"([^"]+)">', out))
    if len(names) != 1:
        raise AssembleError(f"this Mac's Wi-Fi module was not found: {sorted(names)}")
    return names.pop()

def mac_files(fw, board=None):
    """{place in the kit's guest folder: linux name} of this Mac's own files in the firmware package.
    No list of Macs: the radio files carry the module's name, and the installer gathered the rest for this Mac."""
    # Macs with Apple's own radio chip (N1) have one file for Wi-Fi and Bluetooth, MacBook Neo has MediaTek's: no Broadcom module.
    own = any(re.fullmatch(r"apple/centauri/[a-z0-9]+-ftab\.bin|mediatek/.+", n) for n in fw)
    board = None if own else board or wifi_board()
    out = {}
    for name in sorted(fw):
        folder, _, n = name.rpartition("/")
        if board and folder == "brcm" and re.search(rf"apple,{re.escape(board)}\b", n):
            out[("gbhci" if n.startswith("brcmbt") else "gbnet") + "/firmware/" + n] = name
        elif name.startswith("apple/") and not name.startswith(f"apple/{speaker.FOLDER}/"):   # that one: speaker.py
            out[name] = name
        elif name.startswith("mediatek/"):
            out["gbnet/linux/" + name] = name
    if own:
        return out
    if not any(d.startswith("gbnet/") for d in out) or not any(d.startswith("gbhci/") for d in out):
        raise AssembleError(f"no radio firmware for {board}")
    return out

class AssembleError(Exception):
    pass

def build_vendor(kit, tools, python, stock_vendor, fw, files, work, super_src, super_base, vendorfw):
    """Builds vendor.erofs in work/out from the stock vendor. fw: {linux name: bytes}.
    vendorfw: this Mac's firmware folder; its speaker tuning is added there if it is missing."""
    kit, tools, work = Path(kit), Path(tools), Path(work)
    events.step("policy")
    test = kit / "boot/show-log"           # test builds only: Android's messages go to the startup log
    cil = work / "ours.cil"
    cil.write_bytes(b"".join(p.read_bytes() for p in (kit / "device/inquiline.cil", test / "diag.cil") if p.exists()))
    sepolicy.build(super_src, tools, cil, work / "sepolicy", base=super_base, vendor=stock_vendor)
    # The kit is read-only (app bundle): a clone of its guest folder takes this Mac's firmware.
    guest = work / "guest"
    subprocess.run(["cp", "-cR", str(kit / "guest"), str(guest)], check=True)
    apple = work / "apple"
    apple.mkdir()
    for dest, name in files.items():
        p = (apple / dest.removeprefix("apple/")) if dest.startswith("apple/") else guest / dest
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(fw[name])
    events.step("speakers")
    speaker.build(vendorfw, device(), kit, tools, guest / "speaker")
    dt, unpack = devicetree.of(kit / "boot/boot.bin", device()), speaker._session()[0]._fdt_to_dir
    cpu, motion, heat = (f(dt, unpack) for f in (devicetree.processors, devicetree.motion, devicetree.heat))
    events.step("vendor")
    env = {"PATH": f"{tools}:/usr/bin:/bin", "GOOGLEBOOK_GUEST_DIR": str(guest),
           "GOOGLEBOOK_APPLE_FIRMWARE": str(apple), "INQUILINE_SEPOLICY": str(work / "sepolicy"),
           "INQ_TEST": str(test) if test.exists() else "",
           "INQ_MOTION": "1" if motion else "", "INQ_BATTERY": "1" if battery() else "", "INQ_CHIP": chip(), "INQ_CPU": json.dumps(cpu),
           "INQ_POWER": power_profile(kit, dt),
           "INQ_HEAT": json.dumps(heat),
           # MacBook Neo, for now: its external display stays black since the drivers' detailed messages are switched on.
           # Not proven; without them we see whether they are the reason.
           "INQ_QUIET": "1" if device() == "j700" else "",
           "INQ_VENDOR": str(stock_vendor), "INQ_OUT": str(work / "out"), "INQ_TOOLS": str(tools)}
    r = subprocess.run([str(python), "-B", str(kit / "ws/scripts/make_mica_security_port.py")],
                       env=env, capture_output=True, text=True)
    if r.returncode:
        raise AssembleError("vendor build failed: " + (r.stderr or r.stdout)[-600:])
    return work / "out" / "vendor.erofs"
