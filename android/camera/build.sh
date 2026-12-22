#!/bin/bash
# Inquiline Native: the MacBook's built-in camera in Android.
# AOSP 17's V4L2 ("external") camera provider with src/aosp-patches/camera-hal.patch, on the asahi
# apple-isp kernel driver. Output: src/work/guest/camera (program, the libraries the Googlebook vendor
# partition does not have, init file, HAL declaration, configuration).
set -e
GB=/home/builder/gb; A=/home/builder/aosp17; O=$GB/src/work/guest/camera; P=$GB/src/aosp-patches/camera-hal.patch
T=$A/out/target/product/j415
git -C $A/hardware/interfaces apply --reverse --check $P 2>/dev/null || git -C $A/hardware/interfaces apply $P
( cd $A; source build/envsetup.sh >/dev/null; lunch inquiline_j415-cp3a-userdebug >/dev/null 2>&1
  m android.hardware.camera.provider-V1-external-service > $GB/camera-build.log 2>&1 ) || { echo CAMERA BUILD FAILED; grep -E "error|FAILED" $GB/camera-build.log | head -20; tail -5 $GB/camera-build.log; exit 1; }
rm -rf $O; mkdir -p $O/lib64
cp $T/vendor/bin/hw/android.hardware.camera.provider-V1-external-service $O/vendor.inquiline.camera-provider
cp $GB/src/device/inquiline/j415/camera/* $O/
# The AOSP libraries Google's vendor partition does not have; everything else it uses is there.
for l in camera.device-external-impl android.hardware.camera.{common,device,metadata,provider}-V1-ndk android.hardware.camera.provider-V1-external-impl; do cp $T/vendor/lib64/$l.so $O/lib64/; done
ls -la $O; readelf -d $O/vendor.inquiline.camera-provider | grep NEEDED
echo CAMERA_BUILT
