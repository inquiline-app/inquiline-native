# SPDX-License-Identifier: MIT
"""Progress events: one JSON object per line on stdout (read by the macOS app), text on stderr."""
import json, sys, time

JSON = False
_out = sys.stdout   # JSON lines go here even while Asahi code prints (its stdout goes to stderr)
_last = 0.0

def emit(kind, **kw):
    global _last
    if kind == "progress":
        now = time.monotonic()
        if now - _last < 0.5 and kw.get("done") != kw.get("total"):
            return
        _last = now
    if JSON:
        print(json.dumps({"event": kind, **kw}), file=_out, flush=True)
    else:
        if kind == "progress":
            t = kw.get("total") or 0
            pct = f"{100 * kw['done'] / t:5.1f}%" if t else ""
            print(f"\r  {kw.get('step', '')} {pct}", end="", file=sys.stderr, flush=True)
        else:
            print(f"[{kind}] " + " ".join(f"{k}={v}" for k, v in kw.items()), file=sys.stderr, flush=True)

def step(name, **kw): emit("step", name=name, **kw)
def progress(step, done, total, **kw): emit("progress", step=step, done=done, total=total, **kw)
def fail(msg, **kw): emit("error", message=msg, **kw)
