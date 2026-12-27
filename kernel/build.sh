#!/bin/bash
# kernel.sh: Aurora's kernel with its own configuration plus Android's. One kernel for every Mac.
set -euo pipefail
. /home/builder/gb-m4/env.sh; cd $G; O=$G/k3
# Android 17 26Q2 loads its network BPF programs only when uname() is below 7.3, and does not start
# without them. The name carries the real version too.
REAL=$(make -s -C src/linux-new kernelversion)
M="make -C $G/src/linux-new O=$O ARCH=arm64 LLVM=1 HOSTCC=gcc HOSTCXX=g++ KERNELRELEASE=7.2.99-aurora-$REAL -j16"
$M aurora_dist_defconfig asahi.config aurora-dist.config > $O/config.log 2>&1; cp $O/.config $O/aurora.config
python3 config.py $O/aurora.config /home/builder/aosp17/kernel/configs/b/android-6.12/android-base.config /home/builder/gb/kbuild/.config src/linux-new/arch/arm64/configs/asahi.config > android.config
src/linux-new/scripts/kconfig/merge_config.sh -m -O $O $O/aurora.config android.config >> $O/config.log 2>&1
$M olddefconfig >> $O/config.log 2>&1
[ "${1:-}" = config ] && exit
$M Image dtbs > $O/build.log 2>&1
ls -l $O/arch/arm64/boot/Image; strings $O/arch/arm64/boot/Image | grep -m1 'Linux version'
