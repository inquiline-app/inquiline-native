#!/bin/bash
# c2.sh: the video service, from avd/c2 (LineageOS's plus our changes) and avd/ffout, in the AOSP tree
G=/home/builder/gb-m4; A=/home/builder/aosp17; D=$A/vendor/inquiline/c2
mkdir -p $D/ffmpeg; rsync -rc --delete --exclude .git --exclude /ffmpeg $G/avd/c2/ $D/; rsync -rc --delete --exclude pkgconfig $G/avd/ffout/ $D/ffmpeg/
cd $A; source build/envsetup.sh >/dev/null; lunch inquiline_j415-cp3a-userdebug >/dev/null 2>&1
nice -n 10 m -k android.hardware.media.c2-service-ffmpeg > $G/avd/c2.log 2>&1 && echo C2_BUILT || { echo C2_FAILED; grep -A12 'error:' $G/avd/c2.log | head -${LINES_MAX:-90}; tail -5 $G/avd/c2.log; }
ls -l $A/out/target/product/j415/vendor/bin/hw/android.hardware.media.c2-service-ffmpeg
