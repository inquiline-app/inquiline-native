# SPDX-License-Identifier: MIT
"""Speakers and built-in microphones: this Mac's description for Aurora Silicon's speakerguardd (v2).

No Mac is named here. Aurora's own code (../aurora, unchanged) does the work, for every Mac it knows:
  collect()   this model's tuning from Apple's restore image that Aurora pins, read by ranges and
              checked against Aurora's list, with this unit's own calibration from its IORegistry.
              It stays on the user's own startup partition (vendorfw/audio-tuning).
              Apple's settings for some Macs leave out values that macOS adds by itself. Aurora's
              speaker_upgrade adds them, from the same restore image.
  describe()  compiles it for this board and derives the amplifiers' wiring from the device tree:
              params.bin and wiring.conf for Android (/vendor/etc/speakerguardd).
  describe_mic()  compiles the microphone chain of the same tuning: mic.bin. A Mac without a
              microphone array (Mac mini, Mac Studio) has none. It does not depend on the speakers.
A Mac Aurora cannot place yet keeps its speakers off; everything else works. Android proves the
wiring on the hardware itself before it plays a sound (inq-speakerguard).
"""
import hashlib, importlib.machinery, importlib.util, json, logging, subprocess, sys, tempfile
from pathlib import Path
from . import devicetree

HERE = Path(__file__).resolve().parent.parent / "aurora"
FOLDER = "audio-tuning"
ROOT = "System/Library/Audio/Tunings"
AUDIODSP = "System/Library/Components/AudioDSP.component/Contents/MacOS/AudioDSP"

class SpeakerError(Exception):
    """Worth another try: the installation or update stops here and can be run again."""

class NoSpeakers(Exception):
    """This Mac's speakers cannot be protected yet. Not a failed installation."""

def _firmware(name):
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    return importlib.import_module("firmware." + name)

def _session():
    """Aurora's packaging/session modules: (wiring, gen, selfcheck)."""
    d = HERE / "speaker"
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))
    import gen, wiring
    l = importlib.machinery.SourceFileLoader("sgv2_selfcheck", str(d / "speakerguardd-selfcheck"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(l.name, l))
    l.exec_module(m)
    return wiring, gen, m

def pinned(board):
    """(build, url, [{name, sha256}]) of the restore image Aurora takes this board's tuning from."""
    d = HERE / "speaker/images"
    for i in json.loads((d / "index.json").read_text())["images"]:
        aid = i["boards"].get(board + "ap")
        if aid is not None:
            raw = (d / f"{i['build']}-AID{aid}.json").read_bytes()
            if hashlib.sha256(raw).hexdigest() != i["recipes"][str(aid)]:
                raise NoSpeakers("the list of speaker files is damaged")
            return i["build"], i["url"], json.loads(raw)["files"]
    raise NoSpeakers(f"no speaker tuning is known for {board}")

def _stage(board, root):
    """The pinned files, under root as they lie in macOS."""
    ipsw = _firmware("ipsw")
    build, url, files = pinned(board)
    try:
        vol = ipsw.open_system(board, [(build, url)], require_aea=True)[0]
        read = {f["name"]: vol.read_file(vol.resolve(f["source"])[0]) for f in files}
    except (ipsw.IpswUnavailable, _firmware("aea_ro").AeaUnavailable, _firmware("remotezip").RemoteZipUnavailable, OSError) as e:
        raise SpeakerError(f"Apple's speaker files could not be downloaded. Check the internet connection and try again. ({e})") from None
    except (ipsw.IpswError, _firmware("aea_ro").AeaError, _firmware("apfs_ro").ApfsError) as e:
        raise NoSpeakers(str(e)) from None
    for f in files:
        data = read[f["name"]]
        if hashlib.sha256(data).hexdigest() != f["raw_sha256"] or f["transform"] != "identity":
            raise NoSpeakers(f"Apple's file is not the expected one: {f['source']}")
        p = Path(root) / f["name"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return build

def _complete(audiodsp):
    """Aurora's reader of the values that Apple's settings leave out: from the restore image's own AudioDSP,
    where its collector would ask the macOS that runs now, which can be another version."""
    firmware = _firmware("lsm2_fill").__package__
    importlib.import_module("speaker_upgrade")
    sys.modules.setdefault("speaker_upgrade.asahi_firmware", sys.modules[firmware])
    provider = importlib.import_module("speaker_upgrade.fill_provider").default_provider()
    digest = hashlib.sha256(Path(audiodsp).read_bytes()).hexdigest()
    return lambda path, effect, files: provider.read_parameters(path, effect, files, audiodsp, digest)

def _incomplete(c):
    """Whether a bundle still lacks values that Apple's settings leave out. Its speakers would stay off."""
    fill = _firmware("lsm2_fill")
    return fill.needs_fill(c.bundle) and fill.NAME not in c.bundle

def collect(board, dest, stage=_stage):
    """Writes dest/audio-tuning. Without the network it raises: the caller can be run again."""
    at = _firmware("audio_tuning")
    with tempfile.TemporaryDirectory(prefix="inq-speaker-") as t:
        build = stage(board, t)
        def run(argv, **kw):              # the bundle names the restore image's build, not the running macOS
            if build and argv[:3] == ["sysctl", "-n", "kern.osversion"]:
                return subprocess.CompletedProcess(argv, 0, build.encode() + b"\n", b"")
            return subprocess.run(argv, **kw)
        at.lsm2_fill.isolated_read_parameters = _complete(f"{t}/{AUDIODSP}")
        c = at.AudioTuningFWCollection(tunings_root=f"{t}/{ROOT}", audiodsp=f"{t}/{AUDIODSP}", run=run, buzzkill=True)
        if not c.write_fallback(str(dest)):
            raise NoSpeakers("this Mac's speaker tuning could not be collected")

def usable(dest):
    """Whether dest/audio-tuning is a whole bundle of this very Mac. Aurora's installer, which writes it first,
    leaves the missing values to the installed system; here they are added before Android is built."""
    at = _firmware("audio_tuning")
    if not (Path(dest) / FOLDER / at.MANIFEST).exists():
        return False
    c = at.AudioTuningFWCollection(str(dest))
    if not c.bundle or _incomplete(c):
        return False
    m = json.loads(c.bundle[at.MANIFEST])
    return (m.get("board"), m.get("unit_id")) == at.probe_identity()

def conf(mods, hw, dump, sha256):
    wiring, gen, sc = mods
    w = wiring.derive(hw, dump)
    d = wiring.describe(hw, w)
    cap = gen.operating_volume_cap_db(hw["board"])
    # Aurora's temporary "never louder than macOS" limits, by the speakers the tuning names.
    bound = gen.voicing_bound(w["aid"]) or []
    if bound and len(bound) != d["amps"]:
        raise wiring.Refused(f"{len(bound)} speaker limits for {d['amps']} amps")
    low = gen.voicing_lowpass(w["aid"])
    regs = sc.AMP_REGS.get(w["family"])
    out = {"board": hw["board"], "key": w["key"], "family": w["family"], "method": sc.method_of(w), "wiring": w["hash"],
           "sha256": sha256, "plugin": d["plugin"], "format": d["speaker_format"].replace("S24_32LE", "S24LE"),
           "cap": "" if cap is None else round(100 * cap), "rate": w["rate"], "amps": d["amps"],
           "sense": len(w["sense"]), "unit_sense": d["sense"],
           "speaker_pcm": d["speaker_pcm"], "sense_pcm": d["sense_pcm"],
           "unit": ",".join(map(str, w["unit_channels"])), "port": ",".join(map(str, w["sense_ports"]))}
    r = dump.get("tuning", dump).get("volume_range")     # as Aurora: without a stated range its cubic law, here 0
    out["volume"] = r["min_db"] if r and r["max_db"] == 0 else 0
    if bound:
        out["gain"] = ",".join(f"{10 ** (min(b, 0.0) / 20):.9f}" for b in bound)
    if low:
        out["lowpass"] = ",".join([f"{low[0]:.1f}"] + [f"{q:.9f}" for q in gen.butterworth_q(low[1])])
    if regs:
        out["regs"] = ",".join(map(str, regs))
    lines = [f"{k}={v}" for k, v in out.items()]
    lines += [f"amp={a['prefix']}|{a.get('control_prefix', a['prefix'])}|{a.get('v_ch', -1)}|{a.get('i_ch', -1)}" for a in w["amps"]]
    return "\n".join(lines) + "\n"

def _tool(cli, *a):
    r = subprocess.run([cli, *a], capture_output=True, text=True, timeout=300)
    if r.returncode or "warning[lsm2-release-gated]" in r.stderr:
        bad = [l for l in r.stderr.splitlines() if l.startswith(("error", "fatal", "refused", "warning[lsm2"))] or r.stderr.splitlines()[-3:]
        raise NoSpeakers("; ".join(bad)[:400])
    return r.stdout

def _from_dtb(kit, board, read):
    """read(path) on this board's device tree."""
    with tempfile.TemporaryDirectory(prefix="inq-dt-") as t:
        dtb = Path(t) / "board.dtb"
        dtb.write_bytes(devicetree.of(Path(kit) / "boot/boot.bin", board))
        return read(str(dtb))

def describe_mic(bundle, board, unit, kit, tools, out):
    """Writes out/mic.bin. False: this Mac has no microphone array."""
    wiring, blob = _session()[0], Path(out) / "mic.bin"
    try:
        mic = _from_dtb(kit, board, wiring.read_mic_dtb)
        if mic is None:
            return False
        blob.parent.mkdir(parents=True, exist_ok=True)
        _tool(str(Path(tools) / "aurora-speaker-tuning"), "mic-compile", "--board", board, "--unit-id", unit, "--bundle", str(bundle), "-o", str(blob))
        errs = wiring.mic_blob_errors(wiring.mic_blob_header(blob.read_bytes()), board, wiring.describe_mic(mic))
        if errs:
            raise NoSpeakers("; ".join(errs))
        return True
    except (wiring.Refused, devicetree.NoDeviceTree) as e:
        raise NoSpeakers(str(e)) from None

def describe(bundle, board, unit, kit, tools, out):
    """Writes out/params.bin and out/wiring.conf. unit: this Mac's unit ID."""
    wiring, gen, sc = mods = _session()
    cli, out = str(Path(tools) / "aurora-speaker-tuning"), Path(out)
    src, mac = ["--bundle", str(bundle)], ["--board", board, "--unit-id", unit]
    def tool(*a):
        return _tool(cli, *a)
    try:
        # the same admission as Aurora's provisioning: a verified bundle of this unit, and only
        # protections Aurora has proven against macOS
        ident = json.loads(tool("identify", "--json", *src))
        if not (ident.get("verified") is True and ident.get("board") == board and ident.get("unit_id") == unit):
            raise NoSpeakers("the speaker tuning is not this Mac's")
        dump = wiring.tuning_dump(src, cli, strict=True)
        units = wiring.protection_units(dump)
        gen.qualification_policy(board, units)
        gen.playback_policy(ident.get("aid"), units)
        if not gen.runtime_voicing_enabled(board):
            raise NoSpeakers("this Mac's sound shaping is not ready")
        out.mkdir(parents=True, exist_ok=True)
        tool("compile", *mac, *src, "--voicing-pre", "-o", str(out / "params.bin"))
        hw = _from_dtb(kit, board, wiring.read_dtb)
        text = conf(mods, hw, dump, hashlib.sha256((out / "params.bin").read_bytes()).hexdigest())
    except (wiring.Refused, devicetree.NoDeviceTree) as e:
        raise NoSpeakers(str(e)) from None
    (out / "wiring.conf").write_text(text)

def build(vendorfw, board, kit, tools, out):
    """Everything Android needs for this Mac's speakers and microphones, in out. False: the speakers stay off.
    off.txt then says why: inq-speakerguard repeats it in Android's log, so a report from there has the reason too."""
    def off(what, e):
        logging.warning("%s stay off: %s", what, e)
        e = str(e).replace(str(tools) + "/", "")      # no folder of this Mac in a report
        Path(out).mkdir(parents=True, exist_ok=True)
        with open(Path(out) / "off.txt", "a") as f:
            f.write(f"{what} stay off: {' '.join(e.split())[:300]}\n")
    for n in ("params.bin", "wiring.conf", "mic.bin", "off.txt"):
        (Path(out) / n).unlink(missing_ok=True)
    try:
        if not usable(vendorfw):
            collect(board, vendorfw)
        unit = _firmware("audio_tuning").probe_identity()[1]
        if unit is None:
            raise NoSpeakers("this Mac's identity is not readable")
    except NoSpeakers as e:
        off("speakers and built-in microphones", e)
        return False
    ok = []
    for what, files, make in (("built-in microphones", ("mic.bin",), describe_mic), ("speakers", ("params.bin", "wiring.conf"), describe)):
        try:
            ok.append(make(Path(vendorfw) / FOLDER, board, unit, kit, tools, out) is not False)
        except NoSpeakers as e:
            off(what, e)
            for n in files:
                (Path(out) / n).unlink(missing_ok=True)
            ok.append(False)
    return ok[1]
