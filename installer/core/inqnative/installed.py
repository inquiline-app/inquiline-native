# SPDX-License-Identifier: MIT
"""Which drivers the installed Android has, and where this app's own are."""
import json, sys
from pathlib import Path
from . import pins

def engine():
    """The app's engine folder: python/, bin/ (our tool builds) and kit/ side by side."""
    return Path(sys.executable).resolve().parents[2]

def kit_info(kit):
    """{"id", "build"} of the driver kit in the app (build.sh writes it)."""
    p = Path(kit) / "version.json"
    return json.loads(p.read_text()) if p.exists() else {"id": "dev", "build": 0}

RECORD = Path("/Library/Application Support/Inquiline Native/installed.json")

def updating(path=None):
    """Tells the app that Android is being written over and does not start until the update is through (record)."""
    path = Path(path or RECORD)
    old = json.loads(path.read_text()) if path.exists() else {}
    _write(path, {**old, "updating": True})

def record(kit, path=None):
    """Tells the app which drivers Android has now (world-readable; the app compares it with its own kit)."""
    _write(Path(path or RECORD), {"kit": kit_info(kit), "android": pins.GOOGLEBOOK["zip_sha256"]})

def _write(path, what):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o755)    # Aurora's service, which installs, makes folders only root can open
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(what))
    tmp.chmod(0o644)
    tmp.replace(path)
