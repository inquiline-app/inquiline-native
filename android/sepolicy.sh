#!/bin/bash
# Inquiline Native: build vendor precompiled_sepolicy from the Googlebook policy CIL plus
# device/inquiline/j415/sepolicy/inquiline.cil, with the same secilc call init uses.
# Output: $GB/out/sepolicy/{precompiled_sepolicy,vendor_sepolicy.cil}
set -e
GB=/home/builder/gb; A=/home/builder/aosp17; H=$A/out/host/linux-x86/bin
D=$GB/src/work/ws/experiments/erofs-utils/1.9.4/bin/dump.erofs
RAW=$GB/inputs/mica-recovery.raw; O=$GB/out/sepolicy; T=$GB/tmp/sepolicy
[ -x $H/secilc ] || ( cd $A; source build/envsetup.sh >/dev/null; lunch inquiline_j415-cp3a-userdebug >/dev/null 2>&1; m secilc lpunpack >/dev/null 2>&1 )
rm -rf $T; mkdir -p $T/p $O
read S E < <(sgdisk -p $RAW | awk '$7=="super"{print $2, $3}')
dd if=$RAW of=$T/super.img bs=512 skip=$S count=$((E-S+1)) status=none
for p in system system_ext product vendor odm; do $H/lpunpack -p ${p}_a $T/super.img $T/p >/dev/null 2>&1 || true; done
ls $T/p
get() { $D --cat --path="$2" $T/p/$1_a.img > "$3" 2>/dev/null; }
mkdir -p $T/c
get vendor /etc/selinux/plat_sepolicy_vers.txt $T/c/vers; V=$(cat $T/c/vers | tr -d '\n'); echo vendor_plat_vers=$V
get vendor /etc/selinux/precompiled_sepolicy $T/c/orig_precompiled
get vendor /etc/selinux/vendor_sepolicy.cil $T/c/vendor.cil
get vendor /etc/selinux/plat_pub_versioned.cil $T/c/pub.cil
get vendor /build.prop $T/c/vbp; BA=$(grep -h '^ro.board.api_level=' $T/c/vbp | cut -d= -f2); echo board_api=$BA
get system /system/etc/selinux/plat_sepolicy.cil $T/c/plat.cil
get system /system/etc/selinux/mapping/$V.cil $T/c/map.cil
get system /system/etc/selinux/mapping/$V.compat.cil $T/c/compat.cil || true
get system_ext /etc/selinux/system_ext_sepolicy.cil $T/c/se.cil || true
get system_ext /etc/selinux/mapping/$V.cil $T/c/semap.cil || true
get system_ext /etc/selinux/mapping/$V.compat.cil $T/c/secompat.cil || true
get product /etc/selinux/product_sepolicy.cil $T/c/pr.cil || true
get product /etc/selinux/mapping/$V.cil $T/c/prmap.cil || true
get odm /etc/selinux/odm_sepolicy.cil $T/c/odm.cil || true
get system /system/etc/selinux/plat_sepolicy_genfs_${BA:-$V}.cil $T/c/genfs.cil || true
POLVER=$(file $T/c/orig_precompiled | grep -o 'policy v[0-9]*' | tr -dc 0-9); echo policy_version=$POLVER
args() { for f in compat se semap secompat pr prmap pub; do [ -s $T/c/$f.cil ] && echo $T/c/$f.cil; done; echo $1; for f in odm genfs; do [ -s $T/c/$f.cil ] && echo $T/c/$f.cil; done; }
# Same flags as the platform build (system/sepolicy/build/soong/policy.go): -O optimize.
build() { $H/secilc $T/c/plat.cil -m -M true -G -N -O -c $POLVER $T/c/map.cil -o $2 -f /dev/null $(args $1); }
build $T/c/vendor.cil $T/c/rebuilt
if cmp -s $T/c/rebuilt $T/c/orig_precompiled; then echo BASELINE_IDENTICAL; else echo BASELINE_DIFFERS; exit 1; fi
cat $T/c/vendor.cil $GB/src/device/inquiline/j415/sepolicy/inquiline.cil > $O/vendor_sepolicy.cil
build $O/vendor_sepolicy.cil $O/precompiled_sepolicy
# Every added rule must be in the result.
$H/sepolicy-analyze $O/precompiled_sepolicy permissive 2>/dev/null | tr '\n' ' '; echo
rm -rf $T   # 16 GB scratch (super.img + partitions), rebuilt on every run
ls -la $O; echo SEPOLICY_OK
