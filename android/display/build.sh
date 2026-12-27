#!/bin/bash
# hwc.sh: AOSP's display service with hwc/drm_hwcomposer.patch, without Soong's analysis (source changes only)
cd /home/builder/aosp17; G=/home/builder/gb-m4; N=android.hardware.composer.hwc3-service.drm
V=out/soong/.intermediates/external/drm_hwcomposer/$N/android_vendor_arm64_armv8-a_cortex-a53/$N
nice -n 10 prebuilts/build-tools/linux-x86/bin/ninja -j 12 -f out/combined-inquiline_j415.ninja $V > $G/hwc/build.log 2>&1 || { echo HWC BUILD FAILED; grep -A9 'error:' $G/hwc/build.log | head -40; tail -5 $G/hwc/build.log | cut -c1-300; exit 1; }
git -C external/drm_hwcomposer diff > $G/hwc/drm_hwcomposer.patch; cp $V $G/hwc/new.service; ls -la $V; echo HWC_BUILT
