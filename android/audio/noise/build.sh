#!/bin/bash
# libmacns.so: Google's noise suppressor from Android's own source (external/webrtc), for the sound service.
A=/home/builder/aosp17; C=$A/prebuilts/clang/host/linux-x86/clang-r596125; L=$C/android_libc++/platform/aarch64; NDK=/home/builder/gbos/ndk/android-ndk-r28c/toolchains/llvm/prebuilt/linux-x86_64
W=$A/out/soong/.intermediates/external/webrtc/webrtc_audio_processing/android_vendor_arm64_armv8-a_cortex-a53_static_apex10000/webrtc_audio_processing.a
cd $(dirname $0); mkdir -p out
F="--target=aarch64-linux-android35 --sysroot=$NDK/sysroot -O2 -fPIC -fvisibility=hidden -nostdinc++ -isystem $L/include/c++/v1 -isystem $C/include/c++/v1 -std=c++20 -DBINDER_STABILITY_SUPPORT -D__ANDROID_VENDOR__ -DWEBRTC_POSIX -DWEBRTC_LINUX -DWEBRTC_ANDROID -DWEBRTC_ARCH_ARM64 -DWEBRTC_HAS_NEON -I$A/external/webrtc -I$A/external/abseil-cpp -Igen -I$A/frameworks/native/libs/binder/ndk/include_cpp -I$A/frameworks/native/libs/binder/ndk/include_platform -w"
K="-fuse-ld=lld -nostdlib++ -Wl,--gc-sections -Wl,-z,max-page-size=16384 -resource-dir=$(ls -d $NDK/lib/clang/*)"
AB=$(find $A/out/soong/.intermediates/external/abseil-cpp -name '*.a' -path '*vendor_arm64*static*' 2>/dev/null | sort -u | tr '\n' ' ')
$C/bin/clang++ $F $K -shared -Wl,-soname,libmacns.so -Wl,-z,undefs -Wl,-z,nodelete -o out/libmacns.so ns.cc gen/com/android/desktop/video_chat/*.cpp -Wl,--start-group $W $AB -Wl,--end-group $L/lib/libc++_static.a $L/lib/libc++abi.a -lbinder_ndk -llog -lm -ldl || exit 1
$C/bin/clang++ $F $K -o out/nstest nstest.cc -Wl,--allow-shlib-undefined -Lout -lmacns $L/lib/libc++_static.a $L/lib/libc++abi.a -lm -Wl,-rpath,'$ORIGIN' || exit 1
$NDK/bin/llvm-strip out/*; $NDK/bin/llvm-readelf -d out/libmacns.so | grep NEEDED; ls -la out; echo NS_OK
