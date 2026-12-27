#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""aurora_release.py --macos DIR --kit DIR --engine DIR --stage1 DIR --icon FILE --key FILE --version X.Y.Z --output DIR

Makes the signed release directory Aurora's build of our app is packed from: one package for every Mac Aurora
supports, with its startup files made by Aurora's own rules, and our engine, which fetches Android from
Google on the Mac itself. --macos is the macOS folder of the Aurora installer the app is built from.
"""
import argparse, datetime, hashlib, importlib.util, json, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
from inqnative import google, layout, stage2

PROFILE = "android-desktop"
CHANNEL = "stable"                          # the package is always the one inside the app; no channel is looked up online
ESP_BYTES = 500 << 20                       # the EFI partition Aurora's installer plans with
SOURCE = "https://github.com/inquiline-app/inquiline-native/releases"   # named in the catalog; nothing is fetched from it

def load(path):
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

def startup(bundle, kit, stage1, aurora):
    """Aurora's boot bundle: stage 1, the common stage 2 and one for every Mac that starts from its own."""
    m1n1, aur = bundle / "esp/m1n1", bundle / "esp/aurora"
    m1n1.mkdir(parents=True); aur.mkdir()
    shutil.copyfile(stage1 / "aura.bin", aur / "stage1.bin")
    shutil.copyfile(stage1 / "aura-boot.macho", aur / "stage1.macho")
    common = (kit / "boot/boot.bin").read_bytes()
    (m1n1 / "boot.bin").write_bytes(common)
    aura, trees, uboot = stage2.split(common)
    boards = {}
    for board, tree in sorted(trees.items()):
        if not aurora.uses_macho(stage2.chip(tree)):
            continue
        data = aura + tree + uboot
        for name in (f"boot-{board}.bin", f"boot-ctxr-{board}.bin"):
            (m1n1 / name).write_bytes(data)
        boards[board + "ap"] = {"member": f"esp/m1n1/boot-{board}.bin", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    (bundle / "stage2.json").write_text(json.dumps({"schema": 1, "sourceSha256": hashlib.sha256(common).hexdigest(), "boards": boards}))
    efi = bundle / "esp/EFI/BOOT"; efi.mkdir(parents=True)
    shutil.copyfile(kit / "boot/BOOTAA64.EFI", efi / "BOOTAA64.EFI")
    return aurora.boot_chain(bundle, complete_oled=False)[:2]

def main():
    ap = argparse.ArgumentParser()
    for n in ("macos", "kit", "engine", "stage1", "icon", "key", "output"):
        ap.add_argument("--" + n, type=Path, required=True)
    ap.add_argument("--version", required=True)
    a = ap.parse_args()
    scripts = a.macos / "scripts"
    sys.path.insert(0, str(scripts))
    aurora = load(scripts / "assemble-distribution-payload.py")
    catalog = load(scripts / "make-unsigned-catalog.py")
    import supported_models
    macs = supported_models.load()[0]
    a.output.mkdir(parents=True)
    release = a.output / "Profiles" / PROFILE; release.mkdir(parents=True)
    assets = a.output / "offline-artifacts"; assets.mkdir()

    with tempfile.TemporaryDirectory(prefix="inq-release-") as t:
        t = Path(t); bundle = t / "bundle"; bundle.mkdir()
        members, confined = startup(bundle, a.kit, a.stage1, aurora)
        (bundle / "boot.img").write_bytes(b"INQBOOT1".ljust(4096, b"\0"))
        (bundle / "root.img").write_bytes(layout.ROOT_MARK)
        engine = t / "engine.tar.xz"
        with open(engine, "wb") as f:
            tar = subprocess.Popen(["/usr/bin/tar", "-cf", "-", "--uid", "0", "--gid", "0", "--no-mac-metadata", "-C", a.engine, "."], stdout=subprocess.PIPE)
            subprocess.run(["xz", "-T0", "-6"], stdin=tar.stdout, stdout=f, check=True)
            tar.stdout.close()
            if tar.wait():
                raise SystemExit("the engine could not be packed")
        payload = assets / f"{PROFILE}-{a.version}.zip"
        files = {"boot.img": bundle / "boot.img", "root.img": bundle / "root.img", "aurora-volume.icns": a.icon, "android/engine.tar.xz": engine}
        files.update({"esp/" + p.relative_to(bundle / "esp").as_posix(): p for p in (bundle / "esp").rglob("*") if p.is_file()})
        with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for name, p in sorted(files.items()):
                info = zipfile.ZipInfo(name); info.external_attr = 0o100644 << 16
                z.writestr(info, p.read_bytes(), zipfile.ZIP_STORED if name.endswith(".xz") else zipfile.ZIP_DEFLATED)

    boot_size, root_size = f"{layout.MiB}B", f"{layout.area_size(google.remote_gpt(), 0)}B"   # Android's smallest size
    template = {
        "omarchy_target": "apple-silicon-full-os", "name": "Inquiline Native (Android)", "default_os_name": "Inquiline Native",
        "boot_object": "m1n1.bin", "next_object": "m1n1/boot.bin", "package": payload.name, "icon": "aurora-volume.icns",
        "layout_kind": "android-v1", "installation_profile": PROFILE, "recovery_gui": "omarchy-native-v1",
        "partitions": [{"name": "EFI", "type": "EFI", "size": f"{ESP_BYTES}B", "format": "fat", "copy_firmware": True,
                        "copy_installer_data": True, "source": "esp", "volume_id": "0x494e5131"},
                       {"name": "Boot", "type": "Linux", "size": boot_size, "image": "boot.img"}, {"name": "Root", "type": "Linux", "size": root_size, "image": "root.img", "expand": True}],
        "aurora_stage1": {"kind": "common-raw-v1", "qualified_machines": aurora.qualified_machines(macs)},
        "aurora_stage2": {"kind": "board-file-v1", "board_members": members},
        "aurora_macho_boot": {"kind": "padded-ctxr-v1", "stage1_member": "esp/aurora/stage1.macho", "confined_members": confined}}
    metadata = assets / f"installer-data-{PROFILE}.json"
    metadata.write_text(json.dumps({"os_list": [template]}, indent=1) + "\n")

    # The catalog Aurora's installer checks. Its Asahi fields only record where the installer comes from.
    source = json.loads((scripts / "release-inputs-aurora.template.json").read_text())
    inputs = {**{k: source[k] for k in catalog.COMMON_INPUT_KEYS if k in source}, "payload_name": payload.name, "metadata_name": metadata.name,
              "installation_profile": PROFILE, "device_identifiers": macs, "evidence_revision": f"inquiline-{a.version}"}
    models, _ = catalog.model_group(inputs, inputs, assets, SOURCE)
    issued = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    doc = {"schemaVersion": 5, "channel": CHANNEL, "sequence": int(issued.timestamp()), "issuedAt": issued.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "installer": {"minimumVersion": a.version, "latestVersion": a.version, "downloadURL": SOURCE}, "models": models}
    (release / "catalog.json").write_text(json.dumps(doc, indent=1) + "\n")
    signer = ["swift", str(scripts / "catalog-signing.swift")]
    subprocess.run([*signer, "sign", a.key, release / "catalog.json", release / "catalog.json.sig"], check=True)
    public = a.key.with_suffix(".pub")
    shutil.copyfile(public, release / "trust-root.ed25519.pub")
    subprocess.run([scripts / "make-release-descriptor", "--public-key", public, "--base-url", SOURCE, "--default-channel", CHANNEL, "--output", release / "release.json"], check=True)
    (release / "catalog-floor.json").write_text(json.dumps({"schema_version": 1, "minimum_sequence": {CHANNEL: doc["sequence"]}}) + "\n")
    for n in ("release.json", "trust-root.ed25519.pub"):
        shutil.copyfile(release / n, a.output / n)
    print("package", payload.stat().st_size, "Macs", len(macs), "own startup files", len(members))

if __name__ == "__main__":
    main()
