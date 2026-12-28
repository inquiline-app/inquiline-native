# SPDX-License-Identifier: MIT
"""inqnative CLI. --json switches to one JSON event per line (read by the macOS app and Aurora's installer).
  system --root DEV --esp FOLDER   Android's part of an installation made by Aurora's installer
  update --internal | --disk D     new drivers for the installed Android; its data stays
  report --out FOLDER              what Android and the installer say, for "Report a Problem…"; only reads"""
import argparse, subprocess, sys
from pathlib import Path
from . import events, google, installed, report, stream, system, update

def test_source():
    """Test builds only (build.sh writes the note): Google's file from this Mac itself instead of from Google, so that a
    test does not download it again. It is checked like the download; if nothing answers there, Google's is taken."""
    note = Path(__file__).resolve().parent.parent / "test-source"
    if not note.exists():
        return None
    src = stream.HttpSource(note.read_text().strip(), google.pins.GOOGLEBOOK["zip_size"])
    try:
        src._open()
        return src
    except OSError:
        return None

def main():
    ap = argparse.ArgumentParser(prog="inqnative")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("system")
    s.add_argument("--root", required=True); s.add_argument("--esp", required=True)
    s.add_argument("--zip", help="Google's recovery.zip already downloaded")
    s.add_argument("--record", action="store_true", help="note for the app which drivers this Android has")
    u = sub.add_parser("update")
    g = u.add_mutually_exclusive_group(required=True)
    g.add_argument("--internal", action="store_true"); g.add_argument("--disk", help="test: an attached disk image, e.g. disk5")
    u.add_argument("--device-class", default=subprocess.run(["sysctl", "-n", "hw.target"], capture_output=True, text=True).stdout.strip().lower())
    u.add_argument("--installed", help="test: write the installed-version record here")
    u.add_argument("--folder", help="test: download here")
    r = sub.add_parser("report")
    r.add_argument("--out", required=True)
    for n in ("--app", "--logs", "--home", "--note", "--copied"):
        r.add_argument(n, default="" if n == "--app" else None)
    for p in (s, u):
        p.add_argument("--kit"); p.add_argument("--tools")
    a = ap.parse_args()
    events.JSON = a.json
    if a.cmd == "report":
        try:
            report.run(a.out, a.app, a.logs, a.home, a.note, a.copied)
            return 0
        except Exception as e:
            events.fail(str(e), error=type(e).__name__)
            return 1
    kit, tools = a.kit or installed.engine() / "kit", a.tools or installed.engine() / "bin"
    try:
        if a.cmd == "update":
            update.run(None if a.internal else a.disk, kit, tools, a.device_class, a.installed, src=test_source(), **({"folder": a.folder} if a.folder else {}))
            return 0
        system.fill(a.root, a.esp, kit, tools, src=stream.FileSource(a.zip) if a.zip else test_source())
        if a.record:
            installed.record(kit)
        events.emit("done")
        return 0
    except Exception as e:
        events.fail(str(e), error=type(e).__name__)
        return 1

sys.exit(main())
