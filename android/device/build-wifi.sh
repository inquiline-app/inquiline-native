#!/bin/bash
# gb/wifi.sh: libwifi-hal.so, link statistics from the Mac's Wi-Fi driver in front of the vendor
# image's own library. Source: src/device/inquiline/j415/wifi. Output: src/work/guest/wifi
set -e
GB=/home/builder/gb; A=/home/builder/aosp17; O=$GB/src/work/guest/wifi; mkdir -p $O
BIN=$(ls -d /home/builder/gbos/ndk/*/toolchains/llvm/prebuilt/linux-x86_64/bin)
$BIN/aarch64-linux-android35-clang++ -std=c++20 -O2 -fPIC -Wall -Wextra -Werror -fvisibility=hidden -static-libstdc++ \
  -I$A/hardware/interfaces/wifi/legacy_headers/include -I$A/system/core/libcutils/include \
  -I$A/frameworks/opt/net/wifi/libwifi_hal/include \
  -shared -Wl,-soname,libwifi-hal.so -Wl,--exclude-libs,ALL -Wl,--no-undefined \
  $GB/src/device/inquiline/j415/wifi/wifi_hal_mac.cpp -o $O/libwifi-hal.so -llog -ldl
$BIN/llvm-strip $O/libwifi-hal.so
$BIN/llvm-readelf -d $O/libwifi-hal.so | grep -E "NEEDED|SONAME"; $BIN/llvm-readelf --dyn-syms $O/libwifi-hal.so | grep -v " UND " | awk '{print $8}'
ls -la $O/libwifi-hal.so
