#!/bin/bash
# mesa.sh host|android: Aurora's Mesa (Borealis and its OpenGL driver); "host" builds the shader compilers the other needs
set -euo pipefail
G=/home/builder/gb-m4; B=/home/builder/gbos; S=$G/src/mesa-new; export PATH=$G/host-tools-new/bin:$B/llvm/bin:$PATH
COMMON="-Dforce_fallback_for=libdrm,expat -Dallow-fallback-for=libdrm -Dgallium-drivers=aurora -Dvulkan-drivers=aurora -Dglx=disabled -Dgbm=disabled -Dvideo-codecs= -Dgallium-va=disabled -Dbuildtype=release"
case $1 in
host) O=$G/mesa-host-new; export PKG_CONFIG_PATH=$B/llvm/lib/pkgconfig:$B/llvm/share/pkgconfig LD_LIBRARY_PATH=$B/llvm/lib
  [ -f $O/build.ninja ] || meson setup $O $S $COMMON --prefix=$G/host-tools-new -Dllvm=enabled -Dshared-llvm=enabled -Dmesa-clc=enabled -Dinstall-mesa-clc=true -Dprecomp-compiler=enabled -Dinstall-precomp-compiler=true -Dplatforms= -Degl=disabled -Dopengl=false -Dgles1=disabled -Dgles2=disabled
  ninja -C $O install ;;
android) O=$G/mesa-android-new; export LD_LIBRARY_PATH=$B/llvm/lib
  [ -f $O/build.ninja ] || meson setup $O $S $COMMON --cross-file=$B/android-aarch64.cross -Dplatforms=android -Dplatform-sdk-version=35 -Dandroid-stub=true -Dandroid-libbacktrace=disabled -Dllvm=disabled -Dzstd=disabled -Dmesa-clc=system -Dprecomp-compiler=system -Degl=enabled -Dgles1=enabled -Dgles2=enabled -Dopengl=true -Degl-lib-suffix=_aurora -Dgles-lib-suffix=_aurora
  ninja -C $O ;;
esac
