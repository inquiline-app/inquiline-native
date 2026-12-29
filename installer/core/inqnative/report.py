# SPDX-License-Identifier: MIT
"""A report for "Report a Problem…": what Android, the installer and this Mac say, as text files the person can read
before sending. Nothing is sent here, and personal details are taken out first.
None of this needs administrator rights: the app copies the one partition below with macOS's own tools.

Android's part lies in "recovery_a", which Google's image leaves empty: the kernel's first messages of the last two
starts (inqinit) and behind them a ring of what Android and the kernel said, newest over oldest (inq-recorder). What the
drivers of one kind of hardware say in detail has a small ring of its own, a "book".
"""
import os, re, struct, subprocess, tarfile, time, zlib
from pathlib import Path
from . import events, installed

FIRST, SEG, HEAD = 8 << 20, 256 << 10, 4096        # the same in inq-recorder.c
KEEP = 64 << 20                                    # newest text of Android that goes into a report
LARGEST = 10_000_000                               # what our server takes

def starts(b):
    """[text] of the kernel's first messages, the last start first. Up to 1.1 each start had 16 MiB."""
    found, new = [], b[FIRST:FIRST + 8] == b"INQSEG01"
    for at, size in ((0, 4 << 20), (4 << 20, 4 << 20)) if new else ((0, 16 << 20), (16 << 20, 16 << 20)):
        m = re.match(rb"INQLOG02 (\d+)\n", b[at:at + 32])
        if m:
            found.append((int(m[1]), b[at + m.end():at + size].split(b"\0", 1)[0]))
    out = []
    for _, raw in sorted(found, reverse=True):
        lines = []
        for l in raw.decode("utf-8", "replace").split("\n"):
            m = re.match(r"(\d+),\d+,(\d+),[^;]*;(.*)", l)
            lines.append(f"[{int(m[2]) / 1e6:12.6f}] <{int(m[1]) & 7}> {m[3]}" if m else l)
        out.append("\n".join(lines))
    return out

def _book(b, o):
    return b[o + 32:o + 56].split(b"\0")[0].decode("latin-1") if b[o:o + 8] == b"INQDET01" else ""

def books(b):
    """The names of the books in it."""
    return sorted(n for n in {_book(b, o) for o in range(FIRST, len(b) - SEG + 1, SEG)} if re.fullmatch("[A-Za-z ]+", n))

def recorded(b, keep=KEEP, book=""):
    """What inq-recorder kept, oldest first, the newest `keep` bytes of it. A damaged segment is left out. book: "" is Android itself."""
    segs = []
    for o in range(FIRST, len(b) - SEG + 1, SEG):
        magic, seq, run, n, crc = struct.unpack_from("<8sQQII", b, o)
        z = b[o + HEAD:o + HEAD + n]
        if magic == (b"INQDET01" if book else b"INQSEG01") and _book(b, o) == book and n <= SEG - HEAD and zlib.crc32(z) == crc:
            segs.append((seq, run, z))
    out, size, last = [], 0, None
    for seq, run, z in sorted(segs, reverse=True):
        try:
            t = zlib.decompressobj().decompress(z)
        except zlib.error:
            continue
        if last is not None and run != last:
            out.append(b"--- Android was started again after this ---\n")
        last = run; out.append(t); size += len(t)
        if size >= keep:
            break
    return b"".join(reversed(out)).decode("utf-8", "replace")

HIDE = [
    (re.compile(r"\b(https?://)(?:[^\s/@]*@)?([^\s/?#\"'<>)\]},;]+)[^\s\"'<>)\]},;]*"), r"\1\2/…"),
    (re.compile(r"[\w.+-]+@(?=[\w-]+\.[A-Za-z])[\w.-]+"), "<email>"),
    (re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b"), "<mac>"),
    (re.compile(r"\b(?!127\.0\.0\.1\b|0\.0\.0\.0\b)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"), "<ip>"),
    (re.compile(r"(?<![\w:])(?:[23][0-9a-f]{3}|f[cd][0-9a-f]{2}|fe80)(?::[0-9a-f]{0,4}){2,7}(?![\w:])", re.I), "<ip>"),
    (re.compile(r"(\bssid\w*\s*[=:]\s*)(\"[^\"]*\"|[^\s,;}\]]+)", re.I), r"\1<network>"),
    (re.compile(r"(\bAccount\s*\{\s*name=)[^,}]*"), r"\1<account>"),
    (re.compile(r"((?:/storage/emulated/\d+|/sdcard|/data/media/\d+)/)[^\s\"')\]},;:]+"), r"\1<file>"),
    (re.compile(r"(\b(?:lat|lon|lng|latitude|longitude)\w*\s*[=:]\s*)-?\d+\.\d+", re.I), r"\1<place>"),
    (re.compile(r"(\bLocation\[\S+ )-?\d+[.,]\d+,-?\d+[.,]\d+"), r"\1<place>"),
    (re.compile(r"(\b(?:serialno|serial(?:[ _-]?number)?|imei|android_?id|gaid|adid)\s*[=:]\s*)[^\s,;}\]]+", re.I), r"\1<serial>"),
    (re.compile(r"(\b\w*(?:password|passwd|passphrase|psk|secret|token|cookie|authorization)\w*\s*[=:]\s*)(?:(?:bearer|basic)\s+)?(\"[^\"]*\"|[^\s,;}\]]+)", re.I), r"\1<hidden>"),
    (re.compile(r"\b(?=[A-Za-z0-9_-]*[g-zG-Z_-])(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Z])[A-Za-z0-9_-]{40,}={0,2}"), "<token>"),
]

SSID = re.compile(r"\bssid\w*\s*[=:]\s*\"([^\"\n]{3,32})\"|\"([^\"\n]{3,32})\"[-_]?(?:WPA|SAE|OWE|WEP|NONE|FT_|SUITE_B)", re.I)

def networks(text):
    """The names of Wi-Fi networks in it: once one is known, it goes wherever it stands."""
    return {a or b for a, b in SSID.findall(text)}

def clean(text, words=()):
    """text without addresses, names of networks and accounts, places, files and keys. words: this Mac's own secrets."""
    for w in sorted({w for w in words if w and len(w) >= 4}, key=len, reverse=True):
        text = text.replace(w, "<name>")
    for p, to in HIDE:
        text = p.sub(to, text)
    return re.sub(r"/Users/(?!Shared\b)[^/\s\"']+", "/Users/<name>", text)

def _say(*a):
    return subprocess.run(a, capture_output=True, text=True, errors="replace").stdout.strip()

def _own_words(home):
    """What names this Mac or its owner: serial number, hardware ID, computer name, user name."""
    reg = _say("ioreg", "-rd1", "-c", "IOPlatformExpertDevice")
    out = re.findall(r'"(?:IOPlatformSerialNumber|IOPlatformUUID)" = "([^"]+)"', reg)
    out += [_say("scutil", "--get", k) for k in ("ComputerName", "LocalHostName")]
    if home:
        out += [Path(home).name, _say("id", "-F", Path(home).name)]
    return out

def about(app):
    """This Mac and what is installed."""
    rows = [("Report made", time.strftime("%Y-%m-%d %H:%M:%S %z")), ("Inquiline Native", app),
            ("Mac", f"{_say('sysctl', '-n', 'hw.model')} ({_say('sysctl', '-n', 'hw.target')}), {_say('sysctl', '-n', 'machdep.cpu.brand_string')}"),
            ("Memory", f"{int(_say('sysctl', '-n', 'hw.memsize') or 0) >> 30} GB"),
            ("macOS", f"{_say('sw_vers', '-productVersion')} ({_say('sw_vers', '-buildVersion')})"),
            ("Installed drivers", installed.RECORD.read_text() if installed.RECORD.exists() else "none"),
            ("Drivers in the app", str(installed.kit_info(installed.engine() / "kit")))]
    return "\n".join(f"{k}: {v}" for k, v in rows) + "\n\n" + _say("diskutil", "list", "internal") + "\n"

def write(out, app="", logs=None, home=None, b=None, extra=(), note=""):
    """Fills the folder `out`. logs: the app's log folder. b: recovery_a, if it could be read."""
    out, words = Path(out), _own_words(home)
    android, kernel = (recorded(b), starts(b)) if b else ("", [])
    words += networks(android)
    def put(name, text):
        if text.strip():
            (out / name).write_text(clean(text, words), encoding="utf-8")
    put("0 What happened.txt", note)
    put("1 This Mac.txt", about(app))
    if b:
        events.step("android")
        put("2 Android.txt", android and "Times are in UTC.\n" + android)
        for n, t in enumerate(kernel):
            put(f"3 Start of Android, {'last' if n == 0 else 'the one before'}.txt", t)
        for n in books(b):
            put(f"5 Details, {n}.txt", "Times are in UTC.\n" + recorded(b, book=n))
    events.step("mac")
    files = [*sorted(Path(logs).glob("*.log")), *map(Path, extra)] if logs else [*map(Path, extra)]
    for p in files:
        if p.is_file() and not p.is_symlink():
            put("4 " + p.name + ("" if p.suffix == ".txt" else ".txt"), p.read_text("utf-8", "replace")[-(16 << 20):])

def pack(folder, target):
    """The folder as .tar.xz, small enough to send: the oldest of Android's messages go first."""
    folder, android = Path(folder), Path(folder) / "2 Android.txt"
    while True:
        with tarfile.open(target, "w:xz", preset=2) as t:
            for p in sorted(folder.iterdir()):
                i = tarfile.TarInfo("Inquiline Report/" + p.name); i.size, i.mtime = p.stat().st_size, int(time.time())
                with open(p, "rb") as f:
                    t.addfile(i, f)
        size = os.path.getsize(target)
        if size <= LARGEST or not android.exists():
            return size
        text = android.read_bytes(); android.write_bytes(text[int(len(text) * (1 - 0.8 * LARGEST / size)):])

def run(out, app, logs, home, note=None, copied=None):
    """out: an empty folder. copied: what the app copied with the person's password (recovery_a, diagnostics/), if anything."""
    copied = Path(copied) if copied else None
    b = (copied / "recovery_a").read_bytes() if copied and (copied / "recovery_a").exists() else None
    extra = [Path("/private/var/tmp/inquiline-update.jsonl"), Path("/private/var/tmp/inquiline-update.log")]
    if copied and (copied / "diagnostics").is_dir():
        extra += sorted((copied / "diagnostics").iterdir(), key=lambda p: p.stat().st_mtime)[-6:]
    folder = Path(out) / "Inquiline Report"; folder.mkdir()
    write(folder, app, logs, home, b, extra, Path(note).read_text("utf-8", "replace")[:8000] if note else "")
    events.step("pack")
    pack(folder, Path(out) / "report.tar.xz")
    events.emit("done")
