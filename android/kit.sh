#!/bin/bash
# kit.sh: build the vendor kit the Mac installer uses to rebuild vendor_a on the user's Mac.
# Runs the real vendor build once with an audit hook that records every file it reads, then
# copies only our own and AOSP files into gb/out/kit. Google files (the vendor image, the
# compiled policy) and Apple firmware are left out: the installer takes them from the user's
# own download and the user's own macOS.
set -e
GB=/home/builder/gb; WS=$GB/src/work/ws; K=$GB/out/kit; T=$GB/tmp/kit
FLAGS="--audio --vm-compat --locksettings --quiet-absent-hardware --graphics --venus --vulkan-desktop"
rm -rf $K $T; mkdir -p $K/ws/scripts $T
# The stock vendor_a as a standalone EROFS, as the installer will extract it.
python3 - <<PY
import struct
raw='$GB/inputs/mica-recovery.raw';off=5647630336
with open(raw,'rb') as f:
 f.seek(off+1024);sb=f.read(128);assert sb[:4]==bytes.fromhex('e2e1f5e0')
 n=struct.unpack_from('<I',sb,36)[0]*4096;f.seek(off);open('$T/vendor_a.erofs','wb').write(f.read(n))
PY
cat > $T/audit.py <<'PY'
import sys,os,runpy
seen=set()
def hook(ev,args):
 if ev=='open' and isinstance(args[0],(str,bytes,os.PathLike)) and (args[1] in (None,'r','rb') or (isinstance(args[2],int) and not args[2]&3)):
  seen.add(os.path.realpath(os.fsdecode(args[0])) if not isinstance(args[0],int) else '')
 if ev=='subprocess.Popen':
  for a in args[1] or []:
   a=os.fsdecode(a) if isinstance(a,(str,bytes,os.PathLike)) else ''
   if a.startswith('/') and os.path.isfile(a):seen.add(os.path.realpath(a))
sys.addaudithook(hook)
out=sys.argv.pop(1);sys.argv[0]=sys.argv[1];del sys.argv[1]
sys.path.insert(0,os.path.dirname(sys.argv[0]))
try:runpy.run_path(sys.argv[0],run_name='__main__')
finally:open(out,'w').write('\n'.join(sorted(seen)))
PY
export GOOGLEBOOK_TOOLS_DIR=$GB/src/work/tools GOOGLEBOOK_GUEST_DIR=$GB/src/work/guest GOOGLEBOOK_APPLE_FIRMWARE=$GB/inputs/apple
export INQUILINE_SEPOLICY=$GB/out/sepolicy INQ_VENDOR=$T/vendor_a.erofs INQ_OUT=$T/out INQ_TOOLS=$WS/experiments/erofs-utils/1.9.4/bin
cp $GB/src/work/ws/experiments/ext4-tools/e2fsprogs/1.47.4/sbin/debugfs $T/debugfs 2>/dev/null || true
# debugfs is looked up next to the erofs tools in installer mode
ln -sf $WS/experiments/ext4-tools/e2fsprogs/1.47.4/sbin/debugfs $WS/experiments/erofs-utils/1.9.4/bin/debugfs
python3 $T/audit.py $T/read.txt $WS/scripts/make_mica_security_port.py kit $FLAGS > $T/run.log 2>&1 || { tail -20 $T/run.log; exit 1; }
sha256sum $T/out/vendor.erofs | tee $K/reference-vendor.sha256
# Sort what was read: ours/AOSP → kit; Google and Apple → never.
GUEST=$(realpath $GB/src/work/guest); WSR=$(realpath $WS); APPLE=$(realpath $GB/inputs/apple)
while read f; do
 [ -f "$f" ] || continue
 case "$f" in
  $T/*|/usr/*|/proc/*|/etc/*|/dev/*|$WSR/experiments/*) ;;                    # input image, system, tools
  $APPLE/*|*/gbnet/firmware/brcm*|*/gbhci/firmware/brcm*) echo "apple $f" >> $K/excluded.txt ;;
  $(realpath $GB/out/sepolicy)/*) echo "google-derived $f" >> $K/excluded.txt ;;
  $GUEST/*) d=$K/guest/${f#$GUEST/}; mkdir -p $(dirname "$d"); cp "$f" "$d" ;;
  $WSR/scripts/*) cp "$f" $K/ws/scripts/ ;;
  *) # artifacts are symlinks into other trees: keep the path the script asks for
     echo "$f" >> $T/other.txt ;;
 esac
done < $T/read.txt
# Artifacts: map each resolved file back to its ws/artifacts path.
( cd $WS && find -L artifacts -type f -not -path 'artifacts/mica/*' -not -name '*.raw' ) | while read a; do
  r=$(realpath $WS/$a); grep -qxF "$r" $T/other.txt && { mkdir -p $K/ws/$(dirname $a); cp $WS/$a $K/ws/$a; echo "$r" >> $T/mapped.txt; } || true
done
sort -u $T/mapped.txt > $T/m2; sort -u $T/other.txt | comm -23 - $T/m2 > $T/unmapped.txt || true
echo "unmapped reads:"; cat $T/unmapped.txt
cp $WS/scripts/*.py $K/ws/scripts/ 2>/dev/null; rm -f $K/ws/scripts/*.orig*
find $K -name '*.pyc' -delete
python3 $GB/pkgcheck.py $K/guest    # packages Android would refuse on a fresh install
mkdir -p $K/device; cp $GB/src/device/inquiline/j415/sepolicy/inquiline.cil $K/device/
cp /home/builder/aosp17/device/inquiline/j415/charge/vendor.inquiline.charge-control.{rc,xml} $K/guest/power/
python3 $GB/kitcheck.py $GB/out/googlebook.raw $WS/artifacts/mica/outer_gpt.json $T/out/vendor.erofs $GB/installer/inquiline-native/core
# Boot chain, all built from source on ASUS: m1n1 stage 1 + stage 2 with U-Boot (bootbin.sh),
# our kernel (kernel.sh), and inqinit (installer/inquiline-native/boot/inqpart, static, PID 1 of the ramdisk).
mkdir -p $K/boot
cp $GB/out/boot/m1n1-stage1.bin $GB/out/boot/boot.bin $GB/out/Image $K/boot/
aarch64-linux-gnu-gcc -static -O2 -s -o $K/boot/inqinit $GB/installer/inquiline-native/boot/inqpart/inqpart.c
file $K/boot/inqinit | grep -q "ARM aarch64.*statically linked"
cat $K/excluded.txt; du -sh $K; find $K -type f | wc -l
