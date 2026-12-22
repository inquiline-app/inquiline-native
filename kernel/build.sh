#!/bin/bash
# gb/kernel.sh: cross-build the Android kernel (Asahi tree) for the MacBook with LLVM + Rust.
set -e
GB=/home/builder/gb
export PATH=/home/builder/gbos/llvm/bin:/opt/rust/cargo/bin:$PATH RUSTUP_HOME=/opt/rust/rustup CARGO_HOME=/opt/rust/cargo LIBCLANG_PATH=/home/builder/gbos/llvm/lib
K="make -C $GB/src/kernel-src O=$GB/kbuild ARCH=arm64 LLVM=1 HOSTCC=gcc HOSTCXX=g++ -j16"
mkdir -p $GB/kbuild $GB/out
[ -f $GB/kbuild/.config ] || cp $GB/src/kbuild/.config $GB/kbuild/.config
$K olddefconfig >/dev/null
grep -E "^CONFIG_RUST=|^CONFIG_DRM_ASAHI=|^CONFIG_CC_VERSION_TEXT" $GB/kbuild/.config
nice -n 10 $K Image > $GB/kbuild.log 2>&1 || { grep -E "error" $GB/kbuild.log | head -10; echo KERNEL BUILD FAILED; exit 1; }
cp $GB/kbuild/arch/arm64/boot/Image $GB/out/Image
echo "kernel built $(date +%T)"
