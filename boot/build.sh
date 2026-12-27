#!/bin/bash
# bootbin.sh <u-boot-nodtb.bin>: the ESP's boot.bin = Aurora's Aura + the kernel's device trees + U-Boot
set -euo pipefail
G=/home/builder/gb-m4; D=$G/k3/arch/arm64/boot/dts/apple; T=$G/out/dtb; mkdir -p $T $G/out
rm -f $T/*.dtb; A=()
# every Mac Aurora's kernel describes (the same folder also has iPhones, iPads and T2 chips); the M1 and M2 ones first
for d in $(ls $D/t8112-j4*.dtb $D/t8103-j*.dtb $D/t81*.dtb $D/t60*.dtb | awk '!seen[$0]++'); do
  case "$(fdtget $d / model)" in *Mac*) ;; *) continue ;; esac
  n=$(basename $d); cp $d $T/$n
  # Android reads a light's kind from its name ("white:kbd_backlight"); the label would replace that name.
  for l in $(fdtget -l $T/$n /led-controller 2>/dev/null || true); do fdtput -d $T/$n /led-controller/$l label 2>/dev/null || true; done
  A+=(--dtb $T/$n)
done
rm -f $G/out/boot.bin $G/out/boot.bin.json
python3 $G/src/aura/tools/compose_stage2.py --aura $G/src/aura/build/aura.bin --kernel-commit $(git -C $G/src/linux-new rev-parse HEAD) "${A[@]}" --uboot $1 --output $G/out/boot.bin
