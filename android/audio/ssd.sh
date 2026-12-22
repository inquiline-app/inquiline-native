set -e
W=/home/builder/gbos/ssd; cd $W; rm -rf speakersafetyd-2.0.1; tar xzf /home/builder/gb/legacy-audio/ssd-src.tgz 2>/dev/null
NDK=/home/builder/gbos/ndk/android-ndk-r28c; BIN=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin
R=/home/builder/android/prebuilts/rust/linux-x86/1.88.0/bin
export PATH=$R:$PATH CARGO_HOME=$W/cargo
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER=$BIN/aarch64-linux-android35-clang
export CC_aarch64_linux_android=$BIN/aarch64-linux-android35-clang
# AOSP prebuilt std is panic=abort; a panic then exits and init restarts the daemon (kernel relocks volumes on close)
export CARGO_PROFILE_RELEASE_PANIC=abort
export PKG_CONFIG_ALLOW_CROSS=1 PKG_CONFIG_PATH=$W/out/lib/pkgconfig PKG_CONFIG_SYSROOT_DIR=/
cd speakersafetyd-2.0.1
cargo build --release --locked --target aarch64-linux-android 2>&1 | grep -vE "^\s+(Compiling|Downloaded|Downloading)" | tail -25
$BIN/llvm-strip target/aarch64-linux-android/release/speakersafetyd
ls -la target/aarch64-linux-android/release/speakersafetyd; $BIN/llvm-readelf -d target/aarch64-linux-android/release/speakersafetyd | grep NEEDED
cp target/aarch64-linux-android/release/speakersafetyd $W/out/lib/libasound.so /home/builder/gb/legacy-audio/
