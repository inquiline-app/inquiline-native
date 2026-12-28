# SPDX-License-Identifier: MIT
"""The startup files on the EFI partition.

  m1n1/boot.bin             Aurora's Aura + device trees + Aurora's U-Boot (startup_files)
  EFI/BOOT/BOOTAA64.EFI     systemd-boot, which Aurora's U-Boot starts, with its loader/ entry: the kernel command line
  Image, initrd.img         the kernel; Google's first-stage ramdisk with our changes, built here (initrd.py)
  vendorfw/                 this Mac's firmware package, gathered by Aurora's installer

Chain: Apple logo -> stage 1 (startup volume) -> Aura -> U-Boot -> systemd-boot -> Linux kernel -> inqinit -> Android init.
"""
import os, shutil, subprocess, tarfile, uuid
from pathlib import Path
from . import disk, initrd, pins, speaker, stage2

# Kernel command line (the vbmeta digest is that of Google's build, pins.py).
# console=ttynull + logo.nologo: no kernel text or penguin on screen at start or shutdown.
CMDLINE = ("appledrm.show_notch=1 console=ttynull consoleblank=0 log_buf_len=16M quiet loglevel=1 "
           "vt.global_cursor_default=0 logo.nologo panic=0 root=/dev/ram0 rdinit=/inqinit "
           "androidboot.hardware=android-desktop androidboot.hardware.platform=android-desktop "
           "androidboot.slot_suffix=_a "
           f"androidboot.vbmeta.size={pins.GOOGLEBOOK['vbmeta']['size']} androidboot.vbmeta.hash_alg=sha256 "
           f"androidboot.vbmeta.digest={pins.GOOGLEBOOK['vbmeta']['sha256']} "
           "androidboot.vbmeta.device_state=unlocked androidboot.verifiedbootstate=orange "
           "androidboot.veritymode=enforcing printk.devkmsg=on "
           "androidboot.vendor.apex.com.android.hardware.keymint.strongbox.desktop=none "
           "androidboot.vendor.apex.com.android.hardware.audio.desktop=none "
           "firmware_class.path=/vendor/firmware")

# systemd-boot: one entry, started at once, no menu.
LOADER = "default inquiline.conf\ntimeout menu-disabled\neditor no\nauto-entries no\nauto-firmware no\n"
ENTRY = f"title Android\nlinux /Image\ninitrd /initrd.img\noptions {CMDLINE}"
ENTRY_FILE = "loader/entries/inquiline.conf"

# Aurora's own GPU driver, drm/aurora, on M1 and M2 too. The kernel would give those to the older drm/asahi, which
# can leave the GPU at a low clock on firmware 27.2 (aurora-silicon/linux#6652). M3 and later use drm/aurora anyway.
# It needs firmware 27.2, which every installation with Aurora's disk layout has; one made by 0.1 or 0.2 has 13.5
# and stays with drm/asahi.
GPU = "aurora.g13_g14_support=0 drm_aurora.g13_g14_support=1"

FIRST_PART = 101                        # inqpart.c shows Android's partitions with numbers from here

def entry(esp_uuid, names=None):
    """Android finds its disk by this partition's own ID, so no Mac's disk address is written anywhere.
    names: Android's partitions inside the one partition macOS sees, in the order of their table; None on a
    disk divided by 0.1 or 0.2, whose own table names them."""
    e = f"{ENTRY} androidboot.boot_part_uuid={str(uuid.UUID(esp_uuid))}"
    if names:
        e += f" {GPU}"
        e += " androidboot.partition_map=" + ";".join(f"nvme0n1p{FIRST_PART + i},{n}" for i, n in enumerate(names))
    if len(e.partition("options ")[2]) >= 2048:           # arm64's COMMAND_LINE_SIZE
        raise BootError("kernel command line too long")
    return e + "\n"

def partition_uuid(dev):
    """dev: diskutil's name for a partition, or the folder it is mounted on."""
    return disk.query("info", "-plist", str(dev))["DiskUUID"]

OLD_FILES = ("inquiline.env",)          # up to 0.2: read by our own U-Boot

CONFINED = "m1n1/boot-ctxr.bin"

class BootError(Exception):
    pass

def firmware_files(pkg_dir):
    """{name: bytes} from firmware.tar (hard links resolved)."""
    out = {}
    with tarfile.open(Path(pkg_dir) / "firmware.tar") as t:
        for m in t.getmembers():
            if m.isfile():
                out[m.name] = t.extractfile(m).read()
            elif m.islnk():
                out[m.name] = out[m.linkname]
    return out

def make_initrd(init_boot, vendor_boot, kit, tools, fw, device_files):
    # All of them: every driver is built in, and each may look for its file before Android's disk is there.
    mine = {n: fw[n] for n in device_files}
    reg = {n: (Path(kit) / "guest/gbnet/firmware" / n).read_bytes() for n in ("regulatory.db", "regulatory.db.p7s")}
    # The video decoder's firmware (Aurora's own) for every chip; its driver takes the one it needs.
    video = {"apple/" + f.name: f.read_bytes() for f in sorted((Path(kit) / "guest/video/firmware").glob("avd-fw-*.bin"))}
    return initrd.build(init_boot, vendor_boot, mine, {**reg, **video}, (Path(kit) / "boot/inqinit").read_bytes(), str(Path(tools) / "lz4"))

def entry_file(kit, esp_uuid, names=None):
    text = entry(esp_uuid, names)
    if (Path(kit) / "boot/show-log").exists():    # test updates that must show where a start stops
        text = text.replace("console=ttynull", "console=tty0").replace("quiet loglevel=1 ", "loglevel=3 softlockup_panic=1 ")
    return {ENTRY_FILE: text.encode()}

def startup_files(kit, esp, device_class):
    """The second startup stage for this Mac. A Mac that starts from CONFINED (the newest chips; Aurora's
    installer put it there) loads only a limited size, so both files hold just its own device trees."""
    common = (Path(kit) / "boot/boot.bin").read_bytes()
    if not (Path(esp) / CONFINED).exists():
        return {"m1n1/boot.bin": common}
    mine = stage2.for_board(common, device_class)
    return {"m1n1/boot.bin": mine, CONFINED: mine}

def esp_files(kit, initrd_img, esp_uuid, names=None):
    """What starts Android: everything on the ESP from our kit but the second startup stage."""
    kit = Path(kit)
    return {"EFI/BOOT/BOOTAA64.EFI": (kit / "boot/BOOTAA64.EFI").read_bytes(),
            "loader/loader.conf": LOADER.encode(), **entry_file(kit, esp_uuid, names),
            "Image": (kit / "boot/Image").read_bytes(), "initrd.img": initrd_img}

def stage_esp(mnt, files):
    """Writes the files next to the ones in use, on the disk for good. commit_esp switches to them."""
    for n, b in files.items():
        p = Path(mnt) / (n + ".new")
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "wb") as f:
            f.write(b); f.flush(); os.fsync(f.fileno())
        if p.read_bytes() != b:
            raise BootError(f"startup file differs after writing: {n}")

def commit_esp(mnt, files):
    for n in files:
        os.replace(Path(mnt) / (n + ".new"), Path(mnt) / n)
    if "m1n1/boot.bin" in files:
        for n in OLD_FILES:
            (Path(mnt) / n).unlink(missing_ok=True)
    subprocess.run(["sync"])

def keep_speakers(vendorfw, mnt):
    """The speaker tuning, for the next update. Losing it only costs collecting it again."""
    src, dst = Path(vendorfw) / speaker.FOLDER, Path(mnt) / "vendorfw" / speaker.FOLDER
    if src.exists() and not speaker.usable(dst.parent):
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst, copy_function=shutil.copyfile)
        subprocess.run(["sync"])
