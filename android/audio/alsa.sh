set -e
W=/home/builder/gbos/ssd; mkdir -p $W; cd $W
NDK=/home/builder/gbos/ndk/android-ndk-r28c; BIN=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin
[ -d alsa-lib-1.2.14 ] || { curl -sL https://www.alsa-project.org/files/pub/lib/alsa-lib-1.2.14.tar.bz2 | tar xj; }
cd alsa-lib-1.2.14
export CC=$BIN/aarch64-linux-android35-clang AR=$BIN/llvm-ar RANLIB=$BIN/llvm-ranlib STRIP=$BIN/llvm-strip
./configure --host=aarch64-linux-android --prefix=$W/out --with-configdir=/apex/com.android.hardware.audio/etc/alsa \
  --with-plugindir=/apex/com.android.hardware.audio/lib64/alsa-lib --enable-shared --disable-static \
  --disable-python --disable-alisp --disable-topology --disable-ucm --disable-old-symbols --disable-aload \
  --disable-mixer-pymods --with-pcm-plugins="hw" --with-ctl-plugins="" --without-versioned >/tmp/cfg.log 2>&1 || { tail -30 /tmp/cfg.log; exit 1; }
make -j8 >/tmp/mk.log 2>&1 || { grep -E "error" /tmp/mk.log | head -20; exit 1; }
make install >/dev/null 2>&1
ls -la $W/out/lib/ | head; $BIN/llvm-readelf -d $W/out/lib/libasound.so | grep -E "NEEDED|SONAME"
