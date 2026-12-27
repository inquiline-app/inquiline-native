#!/bin/bash
# FFmpeg's stateless V4L2 decoders for Android: static libraries, LGPL parts only.
set -e
V=/home/builder/gb-m4/avd; B=/home/builder/gbos/ndk/android-ndk-r28c/toolchains/llvm/prebuilt/linux-x86_64/bin
mkdir -p $V/ffbuild; cd $V/ffbuild
export PKG_CONFIG_LIBDIR=$V/pc
[ -f config.h ] || ../ffmpeg-9.0.3/configure --prefix=$V/ffout --target-os=android --arch=aarch64 --enable-cross-compile \
 --cc=$B/aarch64-linux-android35-clang --cxx=$B/aarch64-linux-android35-clang++ --ar=$B/llvm-ar --nm=$B/llvm-nm --ranlib=$B/llvm-ranlib --strip=$B/llvm-strip --pkg-config=pkg-config \
 --extra-cflags="-isystem $V/uapi" --enable-pic --disable-shared --enable-static --disable-programs --disable-doc --disable-autodetect --disable-everything --disable-avformat --disable-avdevice --disable-avfilter --enable-swscale --disable-swresample --disable-network \
 --enable-libdrm --enable-v4l2-request --enable-decoder=h264,hevc,vp8,vp9,av1 --enable-hwaccel=h264_v4l2request,hevc_v4l2request,vp8_v4l2request,vp9_v4l2request,av1_v4l2request
make -j16 install
