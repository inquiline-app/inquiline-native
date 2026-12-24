# SPDX-License-Identifier: MIT
"""inqnative CLI. --json switches to one JSON event per line (used by the macOS app).
  check                         eligibility of this Mac
  install --image FILE [--userdata-gb N]    test install into a disk image
  install --internal            real install (root + INQ_ALLOW_REAL_DISK=1 only)
  update --internal | --disk D  new drivers for the installed Android; its data stays"""
import argparse, json, os, platform, plistlib, shutil, subprocess, sys
from . import events, google, layout, install, stream, update

SUPPORTED = {"MacBookAir10,1": "MacBook Air (M1, 2020)", "Mac14,2": "MacBook Air (13-inch, M2, 2022)", "Mac14,15": "MacBook Air (15-inch, M2, 2023)"}

def sh(*a):
    return subprocess.run(a, stdout=subprocess.PIPE, text=True).stdout.strip()

def check():
    model = sh("sysctl", "-n", "hw.model")
    ver = platform.mac_ver()[0]
    root = shutil.disk_usage("/")
    fixed = layout.fixed_size(google.remote_gpt()) + install.STUB_SIZE
    need = fixed + layout.USERDATA_MIN
    batt = sh("pmset", "-g", "batt")
    res = {
        "model": model, "model_name": SUPPORTED.get(model, model), "supported": model in SUPPORTED,
        "macos": ver, "macos_ok": tuple(map(int, ver.split(".")[:2])) >= (13, 5),
        "free_bytes": root.free, "need_bytes": need, "space_ok": root.free > need + 38 * install.GB,
        "on_ac": "AC Power" in batt, "filevault": "On" in sh("fdesetup", "status"),
    }
    res["ok"] = res["supported"] and res["macos_ok"] and res["space_ok"]
    events.emit("check", **res)
    return 0 if res["ok"] else 1

def main():
    ap = argparse.ArgumentParser(prog="inqnative")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    i = sub.add_parser("install")
    g = i.add_mutually_exclusive_group(required=True)
    g.add_argument("--image"); g.add_argument("--internal", action="store_true")
    i.add_argument("--userdata-gb", type=int, default=20)
    i.add_argument("--android-bytes", type=int, help="all the space Android gets (the app's size slider)")
    i.add_argument("--state")
    i.add_argument("--no-download", action="store_true", help="partition only (demo/test)")
    i.add_argument("--zip", help="Google's recovery.zip already downloaded (the app's cache)")
    i.add_argument("--apple", required=True, help="Apple files the app fetched (AppleFiles.swift)")
    i.add_argument("--device-class", default=sh("sysctl", "-n", "hw.target").lower())
    i.add_argument("--kit"); i.add_argument("--tools")
    i.add_argument("--als", help="test: folder with apple/aop-als-cal.bin instead of this Mac's")
    i.add_argument("--owner", help="macOS account that owns the startup disk")
    i.add_argument("--owner-pipe", help="named pipe the app sends the owner's password through")
    u = sub.add_parser("update")
    g = u.add_mutually_exclusive_group(required=True)
    g.add_argument("--internal", action="store_true"); g.add_argument("--disk", help="test: an attached disk image, e.g. disk5")
    u.add_argument("--device-class", default=sh("sysctl", "-n", "hw.target").lower())
    u.add_argument("--kit"); u.add_argument("--tools")
    u.add_argument("--installed", help="test: write the installed-version record here")
    a = ap.parse_args()
    events.JSON = a.json
    try:
        if a.cmd == "check":
            return check()
        if a.cmd == "update":
            update.run(None if a.internal else a.disk, a.kit, a.tools, a.device_class, a.installed)
            return 0
        password = None
        if a.owner_pipe:          # first, before any disk change: the app is waiting to send it
            with open(a.owner_pipe) as f:
                password = f.read()
        target = install.ImageTarget(a.image) if a.image else install.InternalTarget()
        state = a.state or ((a.image or "/var/db/inqnative") + ".state.json")
        opts = {"apple_dir": a.apple, "device_class": a.device_class, "kit": a.kit, "tools": a.tools,
                "als_dir": a.als, "vendorfw": state.removesuffix(".json") + ".vendorfw",
                "owner": a.owner, "password": password,
                "installed": a.image and a.image + ".installed.json"}
        src = stream.FileSource(a.zip) if a.zip else None
        userdata = install.userdata_for(a.android_bytes) if a.android_bytes else a.userdata_gb * install.GB
        if userdata < layout.USERDATA_MIN:
            raise ValueError("not enough space for Android")
        install.run(target, userdata, state, download=not a.no_download, src=src, opts=opts)
        return 0
    except Exception as e:
        events.fail(str(e), error=type(e).__name__)
        return 1

sys.exit(main())
