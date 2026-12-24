set -e
W=/home/builder/gbos/ssd; cd $W
NDK=/home/builder/gbos/ndk/android-ndk-r28c; BIN=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin
R=/home/builder/aosp17/prebuilts/rust-toolchain/linux-x86/1.96.0/bin
export PATH=$R:$PATH CARGO_HOME=$W/cargo CARGO_NET_OFFLINE=true
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER=$BIN/aarch64-linux-android35-clang
export CC_aarch64_linux_android=$BIN/aarch64-linux-android35-clang
# AOSP prebuilt std is panic=abort; a panic then exits and init restarts the daemon (kernel relocks volumes on close)
export CARGO_PROFILE_RELEASE_PANIC=abort
# AOSP 17 builds its std with BTI; every crate has to match it
export RUSTC_BOOTSTRAP=1 CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS=-Zbranch-protection=bti
export PKG_CONFIG_ALLOW_CROSS=1 PKG_CONFIG_PATH=$W/out/lib/pkgconfig PKG_CONFIG_SYSROOT_DIR=/
cd /home/builder/gb/src/oss/speakersafetyd; export CARGO_TARGET_DIR=/home/builder/gb/tmp/ssd-target
cargo build --release --locked --target aarch64-linux-android 2>&1 | grep -vE "^\s+(Compiling|Downloaded|Downloading)" | tail -25
$BIN/llvm-strip /home/builder/gb/tmp/ssd-target/aarch64-linux-android/release/speakersafetyd
ls -la /home/builder/gb/tmp/ssd-target/aarch64-linux-android/release/speakersafetyd; $BIN/llvm-readelf -d /home/builder/gb/tmp/ssd-target/aarch64-linux-android/release/speakersafetyd | grep NEEDED
cp /home/builder/gb/tmp/ssd-target/aarch64-linux-android/release/speakersafetyd $W/out/lib/libasound.so /home/builder/gb/legacy-audio/
