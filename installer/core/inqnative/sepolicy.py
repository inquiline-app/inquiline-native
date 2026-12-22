# SPDX-License-Identifier: MIT
"""Compile the vendor SELinux policy on the user's Mac.

The policy is Google's platform and vendor CIL (read from the user's own download, in the
super partition) plus our device/inquiline/j415/sepolicy/inquiline.cil, compiled with the
same secilc flags init uses. Python port of gb/sepolicy.sh. First the stock policy is rebuilt
and must equal Google's precompiled_sepolicy byte for byte: that proves the inputs and the
compiler match before our rules are added.
"""
import os, struct, subprocess, tempfile
from pathlib import Path
from . import lp

SELINUX_MAGIC = 0xF97CFF8C

class PolicyError(Exception):
    pass

class Super:
    """Logical partitions of a super partition held in a file or a disk device at byte `base`."""
    def __init__(self, path, base=0):
        self.path, self.base = str(path), base
        with open(self.path, "rb") as f:
            f.seek(base)
            self.parts = lp.parse(f.read(1 << 20))

    def offset(self, name):
        ext = self.parts.get(name)
        if not ext:
            return None
        if len(ext) != 1:
            raise PolicyError(f"{name}: {len(ext)} extents")
        return self.base + ext[0][0]

def policy_version(blob):
    magic, n = struct.unpack_from("<II", blob, 0)
    if magic != SELINUX_MAGIC:
        raise PolicyError("not a binary SELinux policy")
    return struct.unpack_from("<I", blob, 8 + n)[0]

def build(super_img, tools, our_cil, out_dir, base=0, vendor=None):
    """Writes precompiled_sepolicy and vendor_sepolicy.cil to out_dir.
    vendor: optional standalone stock vendor EROFS (else vendor_a in super)."""
    tools, out_dir = Path(tools), Path(out_dir)
    sup = Super(super_img, base)
    dump, secilc = str(tools / "dump.erofs"), str(tools / "secilc")

    def get(part, path):
        if part == "vendor" and vendor:
            src, off = str(vendor), 0
        else:
            off = sup.offset(part + "_a")
            if off is None:
                return b""
            src = sup.path
        r = subprocess.run([dump, f"--offset={off}", f"--path={path}", "--cat", src], capture_output=True)
        return r.stdout if r.returncode == 0 else b""

    with tempfile.TemporaryDirectory(prefix="inq-sepolicy-") as t:
        t = Path(t)
        def put(name, data):
            p = t / name
            p.write_bytes(data)
            return str(p) if data else None
        vers = get("vendor", "/etc/selinux/plat_sepolicy_vers.txt").decode().strip()
        if not vers:
            raise PolicyError("vendor has no plat_sepolicy_vers.txt")
        stock = get("vendor", "/etc/selinux/precompiled_sepolicy")
        vendor_cil = get("vendor", "/etc/selinux/vendor_sepolicy.cil")
        board = next((l.split("=", 1)[1] for l in get("vendor", "/build.prop").decode(errors="replace").splitlines()
                      if l.startswith("ro.board.api_level=")), "") or vers
        plat = put("plat.cil", get("system", "/system/etc/selinux/plat_sepolicy.cil"))
        mapping = put("map.cil", get("system", f"/system/etc/selinux/mapping/{vers}.cil"))
        if not (stock and vendor_cil and plat and mapping):
            raise PolicyError("policy files missing from the image")
        # Same order as gb/sepolicy.sh (and init's own compile).
        before = [put(n, get(p, path)) for n, p, path in [
            ("compat.cil", "system", f"/system/etc/selinux/mapping/{vers}.compat.cil"),
            ("se.cil", "system_ext", "/etc/selinux/system_ext_sepolicy.cil"),
            ("semap.cil", "system_ext", f"/etc/selinux/mapping/{vers}.cil"),
            ("secompat.cil", "system_ext", f"/etc/selinux/mapping/{vers}.compat.cil"),
            ("pr.cil", "product", "/etc/selinux/product_sepolicy.cil"),
            ("prmap.cil", "product", f"/etc/selinux/mapping/{vers}.cil"),
            ("pub.cil", "vendor", "/etc/selinux/plat_pub_versioned.cil")]]
        after = [put(n, get(p, path)) for n, p, path in [
            ("odm.cil", "odm", "/etc/selinux/odm_sepolicy.cil"),
            ("genfs.cil", "system", f"/system/etc/selinux/plat_sepolicy_genfs_{board}.cil")]]
        ver = policy_version(stock)

        def compile(vendor_path, out):
            cmd = [secilc, plat, "-m", "-M", "true", "-G", "-N", "-O", "-c", str(ver), mapping,
                   "-o", str(out), "-f", "/dev/null", *[a for a in before if a], vendor_path, *[a for a in after if a]]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                raise PolicyError("secilc: " + (r.stderr or r.stdout).strip()[-400:])
            return Path(out).read_bytes()

        if compile(put("vendor.cil", vendor_cil), t / "rebuilt") != stock:
            raise PolicyError("stock policy does not rebuild identically")
        out_dir.mkdir(parents=True, exist_ok=True)
        merged = out_dir / "vendor_sepolicy.cil"
        merged.write_bytes(vendor_cil + Path(our_cil).read_bytes())
        compile(str(merged), out_dir / "precompiled_sepolicy")
    return out_dir
