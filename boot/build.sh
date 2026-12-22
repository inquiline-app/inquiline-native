#!/bin/bash
# Build our own m1n1 stage 2 + device trees + U-Boot (boot.bin for the Inquiline Native ESP),
# from source: m1n1 (MIT), U-Boot (GPL-2.0), device trees from our kernel tree (GPL-2.0/MIT).
# U-Boot is made silent: no output on screen and no autoboot wait.
set -e
GB=/home/builder/gb; B=$GB/src/boot; O=$GB/out/boot; mkdir -p $O
# Device trees: all Apple ones from our kernel tree (m1n1 picks the right one at boot).
PATH=/home/builder/gbos/llvm/bin:$PATH make -C $GB/src/kernel-src O=$GB/kbuild ARCH=arm64 LLVM=1 HOSTCC=gcc HOSTCXX=g++ -j16 dtbs >/dev/null
# U-Boot
cd $B/u-boot
python3 - <<'X'
p='board/apple/mac/mac.env'; s=open(p).read()
s=s.replace('stdout=vidconsole,serial','stdout=serial').replace('stderr=vidconsole,serial','stderr=serial')
if 'silent=' not in s: s+='silent=1\n'
open(p,'w').write(s)
X
cat > $O/uboot.fragment <<'X'
CONFIG_BOOTDELAY=0
CONFIG_SILENT_CONSOLE=y
CONFIG_SILENT_U_BOOT_ONLY=y
CONFIG_SILENT_CONSOLE_UNTIL_ENV=y
# CONFIG_TOOLS_MKEFICAPSULE is not set
# CONFIG_VIDEO_LOGO is not set
# CONFIG_SPLASH_SCREEN is not set
# Boot Android the way that was proven on this Mac: kernel through its EFI stub (bootefi), U-Boot's own
# device tree, initrd via EFI LoadFile2. Files come from the ESP m1n1 names (fw_dev_part); the kernel
# command line is in inquiline.env there (written by the installer). bootflow scan stays as fallback.
CONFIG_BOOTCOMMAND="load ${storage_interface} ${fw_dev_part} ${scriptaddr} inquiline.env && env import -t ${scriptaddr} ${filesize} && load ${storage_interface} ${fw_dev_part} ${kernel_addr_r} Image && setenv ksize ${filesize} && load ${storage_interface} ${fw_dev_part} ${ramdisk_addr_r} initrd.img && bootefi ${kernel_addr_r}:${ksize} ${ramdisk_addr_r}:${filesize}; bootflow scan -b"
X
make -s CROSS_COMPILE=aarch64-linux-gnu- O=$O/uboot apple_m1_defconfig
scripts/kconfig/merge_config.sh -m -O $O/uboot $O/uboot/.config $O/uboot.fragment >/dev/null
make -s CROSS_COMPILE=aarch64-linux-gnu- O=$O/uboot olddefconfig
make -s CROSS_COMPILE=aarch64-linux-gnu- O=$O/uboot -j16
# m1n1 stage 2, without a logo: Apple's logo, a short black screen, then Android's animation.
cd $B/m1n1; export PATH=$HOME/.cargo/bin:$PATH
grep -q INQUILINE_NO_LOGO src/fb.c || python3 - <<'X'
p='src/fb.c'; s=open(p).read()
old='    printf("fb: display logo\\n");\n'
assert s.count(old)==1
s=s.replace(old,'    /* INQUILINE_NO_LOGO: Inquiline Native shows no loader logo. */\n    return;\n'+old)
open(p,'w').write(s)
X
 make -s ARCH=aarch64-linux-gnu- RELEASE=1 -j16 >/dev/null
# boot.bin = m1n1 + DTBs + gzip(U-Boot)
# Stage 1 (installed into the startup volume by kmutil in recoveryOS): chainloads m1n1/boot.bin
# from our EFI system partition. Same no-logo m1n1, built with CHAINLOADING.
make -s clean; make -s ARCH=aarch64-linux-gnu- RELEASE=1 CHAINLOADING=1 -j16 >/dev/null && grep -q CHAINLOADING build/build_cfg.h && cp build/m1n1.bin $O/m1n1-stage1.bin
make -s clean; make -s ARCH=aarch64-linux-gnu- RELEASE=1 -j16 >/dev/null
cat build/m1n1.bin $GB/kbuild/arch/arm64/boot/dts/apple/*.dtb <(gzip -9 -c $O/uboot/u-boot-nodtb.bin) > $O/boot.bin
ls -la $O/boot.bin; grep -E "BOOTDELAY|SILENT" $O/uboot/.config
