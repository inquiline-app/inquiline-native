#!/bin/bash
# SPDX-License-Identifier: MIT
# Builds the open-source command-line tools the installer runs on the user's Mac
# (arm64, statically linked against their own deps, no Homebrew at run time).
# Output: tools/out/bin. Build-time needs: Xcode CLT, autoconf/automake/libtool.
# POLICY_SRC: path to guest_graphics_memfd_policy.c (gbos-vm/tools-src on ASUS).
set -euo pipefail
cd "$(dirname "$0")"; T=$PWD; SRC=$T/src; P=$SRC/prefix; OUT=$T/out; mkdir -p "$SRC" "$P" "$OUT/bin" "$T/dl"
export MACOSX_DEPLOYMENT_TARGET=13.5 CFLAGS="-O2 -arch arm64" LDFLAGS="-arch arm64"
J=$(sysctl -n hw.ncpu)
fetch() { # url sha256 -> unpacks into $SRC/name, prints dir
  local f="$T/dl/$(basename "$1")" d="$SRC/$3"
  [ -f "$f" ] || { curl -fL --retry 3 -o "$f.part" "$1"; mv "$f.part" "$f"; }
  [ "$(shasum -a 256 "$f" | cut -d' ' -f1)" = "$2" ] || { echo "checksum mismatch: $f" >&2; exit 1; }
  rm -rf "$d"; mkdir -p "$d"; tar xzf "$f" -C "$d" --strip-components=1
}
log() { echo "== $*"; }

log lz4 1.10.0 '(BSD-2)'
fetch https://github.com/lz4/lz4/releases/download/v1.10.0/lz4-1.10.0.tar.gz 537512904744b35e232912055ccf8ec66d768639ff3abe5788d90d792ec5f48b lz4
make -C "$SRC/lz4" -j$J lib lz4 >/dev/null
make -C "$SRC/lz4/lib" install PREFIX="$P" >/dev/null; rm -f "$P"/lib/liblz4*.dylib
cp "$SRC/lz4/lz4" "$OUT/bin/"

log erofs-utils 1.9.4 '(GPL-2.0+)'
fetch https://git.kernel.org/pub/scm/linux/kernel/git/xiang/erofs-utils.git/snapshot/erofs-utils-1.9.4.tar.gz 7d135aa2550326a5acf20f53c518aea5a8900015ce50700044e40f818c31dd80 erofs
( cd "$SRC/erofs" && ./autogen.sh >/dev/null 2>&1 &&
  PKG_CONFIG_LIBDIR="$P/lib/pkgconfig" ./configure --disable-fuse --without-selinux --without-libzstd --without-libdeflate \
     --without-qpl --without-xxhash --without-uuid --without-libcurl --without-openssl --without-libxml2 --without-json-c \
     --without-libnl3 --disable-lzma >/dev/null &&
  make -j$J >/dev/null )
for b in mkfs/mkfs.erofs fsck/fsck.erofs dump/dump.erofs; do cp "$SRC/erofs/$b" "$OUT/bin/"; done

log e2fsprogs 1.47.4 '(GPL-2.0)'
fetch https://mirrors.edge.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/v1.47.4/e2fsprogs-1.47.4.tar.gz da274408bebbfd13a5a2fc3cfc66e3ffff17c48534673aa67f88d49b99123b96 e2fs
( cd "$SRC/e2fs" && ./configure --disable-nls --disable-fuse2fs --disable-e2initrd-helper >/dev/null && make -j$J libs >/dev/null &&
  make -C misc mke2fs >/dev/null && make -C debugfs debugfs >/dev/null )
cp "$SRC/e2fs/misc/mke2fs" "$SRC/e2fs/debugfs/debugfs" "$OUT/bin/"

log "AOSP external/selinux f43d51b (libsepol LGPL-2.1, secilc BSD-2)": Android's own build of the policy compiler
# Upstream 3.11 lacks the Android policy flags (netlink route/getneigh), so its output differs from
# Google's precompiled_sepolicy. The installer requires a byte-identical stock rebuild.
A=$SRC/aosp-selinux; rm -rf "$A"; mkdir -p "$A"
( cd "$A" && git init -q && git fetch -q --depth 1 https://android.googlesource.com/platform/external/selinux f43d51bda8d1d2e81b20af3d7cf0feb768d57d9f &&
  git checkout -q FETCH_HEAD && [ "$(git rev-parse HEAD)" = f43d51bda8d1d2e81b20af3d7cf0feb768d57d9f ] )
make -s -C "$A/libsepol/src" libsepol.a CFLAGS="$CFLAGS -Wno-error -D_DARWIN_C_SOURCE" >/dev/null
mkdir -p "$SRC/aosp-inc/sepol"; ln -sfn "$A/libsepol/cil/include/cil" "$SRC/aosp-inc/sepol/cil"   # secilc includes <sepol/cil/cil.h>
cc $CFLAGS -I"$SRC/aosp-inc" -I"$A/libsepol/include" "$A/secilc/secilc.c" "$A/libsepol/src/libsepol.a" -o "$OUT/bin/secilc"
if [ -n "${POLICY_SRC:-}" ]; then
  cc $CFLAGS -I"$A/libsepol/include" "$POLICY_SRC" "$A/libsepol/src/libsepol.a" -o "$OUT/bin/guest_graphics_memfd_policy"
fi

log "aurora-speaker-tuning (Aurora Silicon speakerguardd, MIT)": compiles a Mac's own speaker tuning for the protection
# SGSRC: the pinned speakerguardd checkout with its crates vendored (gb-m4/speaker on ASUS prepares it).
if [ -n "${SGSRC:-}" ]; then
  ( cd "$SGSRC" && CARGO_NET_OFFLINE=true cargo build --release -p aurora-speaker-tuning )
  cp "$SGSRC/target/release/aurora-speaker-tuning" "$OUT/bin/"; strip -x "$OUT/bin/aurora-speaker-tuning"; codesign -f -s - "$OUT/bin/aurora-speaker-tuning"
fi

for b in "$OUT"/bin/*; do otool -L "$b" | grep -v -e /usr/lib/ -e /System/ -e ':$' && { echo "non-system dylib in $b" >&2; exit 1; }; done
log done; ls -la "$OUT/bin"

log CPython 3.13.18 standalone '(PSF-2.0)': runs the installer core inside the app
PY=https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz
f="$T/dl/python.tgz"
[ -f "$f" ] || { curl -fL --retry 3 -o "$f.part" "$PY"; mv "$f.part" "$f"; }
[ "$(shasum -a 256 "$f" | cut -d' ' -f1)" = d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8 ] || { echo "checksum mismatch: $f" >&2; exit 1; }
rm -rf "${OUT:?}/python"; tar xzf "$f" -C "$OUT"
# Not needed by the installer: tests, GUI, package installer, headers, docs.
L="${OUT:?}/python/lib/python3.13"
rm -rf "${L:?}"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data} "${L:?}"/site-packages/pip* "${OUT:?}"/python/bin/pip* "${OUT:?}/python/share" "${OUT:?}/python/include"
rm -rf "${OUT:?}"/python/lib/{libtcl,libtk,tcl,tk,itcl,thread}*
find "$OUT/python" -name __pycache__ -type d -prune -exec rm -rf {} +
"$OUT/python/bin/python3" -c 'import zlib, hashlib, plistlib, ssl, ctypes, json' && du -sh "$OUT/python"
