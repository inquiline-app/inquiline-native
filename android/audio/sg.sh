#!/bin/bash
# Builds Aurora's speakerguardd, unchanged, for Android: libsgv2.so (its LV2 plugin) and the tuning compiler for this PC.
# Crates come from AOSP's own copies (external/rust); only the workspace files are adapted, in a copy.
set -e; exec 2>&1
G=/home/builder/gb-m4; W=$G/speaker/build; A=/home/builder/aosp17
R=$A/prebuilts/rust-toolchain/linux-x86/1.96.0/bin; BIN=/home/builder/gbos/ndk/android-ndk-r28c/toolchains/llvm/prebuilt/linux-x86_64/bin
mkdir -p $W; rsync -a --delete --exclude .git --exclude target $G/src/speakerguardd/ $W/src/
mkdir -p $W/vendor; for c in serde serde_core serde_derive serde_json itoa memchr zmij sha2 digest block-buffer crypto-common generic-array typenum cfg-if cpufeatures-0.2 cpufeatures tar filetime flate2 miniz_oxide adler2 simd-adler32 crc32fast libm libc proc-macro2 quote syn unicode-ident version_check; do
  [ -d $W/vendor/$c ] && continue; s=$A/external/rust/android-crates-io/crates/$c; [ -d $s ] || continue; cp -rL $s $W/vendor/$c; echo '{"files":{}}' > $W/vendor/$c/.cargo-checksum.json; done
for c in version_check-0.9.5 cpufeatures-0.2.17; do f=$(ls /home/builder/gbos/ssd/cargo/registry/cache/*/$c.crate ~/.cargo/registry/cache/*/$c.crate 2>/dev/null | head -1); [ -n "$f" ] && [ ! -d $W/vendor/$c ] && tar xzf $f -C $W/vendor && echo '{"files":{}}' > $W/vendor/$c/.cargo-checksum.json; done
# The maths library in exactly the version Aurora pins: AOSP's copy is older and works out square roots step by step
# instead of with the processor's own instruction (two thirds of the engine's time). The compiler's sources carry it.
M=$R/../lib/rustlib/src/rust/library/compiler-builtins/libm; V=$(grep -A1 'name = "libm"' $G/src/speakerguardd/Cargo.lock | sed -n 's/^version = "\(.*\)"/\1/p')
grep -q "^version = \"$V\"" $M/Cargo.toml || { echo "libm $V is not in this Rust toolchain"; exit 1; }
rm -rf $W/vendor/libm; cp -rL $M $W/vendor/libm; echo '{"files":{}}' > $W/vendor/libm/.cargo-checksum.json
cd $W/src; rm -f Cargo.lock
sed -i '/dependencies.miniz_oxide\]/,/^$/s/version = "0.8.5"/version = "0.9"/' $W/vendor/flate2/Cargo.toml
python3 - <<'P'
import re,glob
for p in glob.glob('crates/*/Cargo.toml'):
    s=open(p).read(); s=re.sub(r'\[dev-dependencies\]\n(?:(?!\[).*\n?)*','',s); open(p,'w').write(s)
P
# Android has no /run: the supervisor's runtime folder is a tmpfs folder init makes.
sed -i 's#"/run/speakerguardd"#"/dev/speakerguardd"#' crates/sgv2-supervisor/src/main.rs
[ $(grep -c '"/dev/speakerguardd"' crates/sgv2-supervisor/src/main.rs) = 1 ] || { echo "the supervisor's runtime path changed"; exit 1; }
set -o pipefail; export PATH=$R:$PATH CARGO_HOME=$W/cargo CARGO_NET_OFFLINE=true CARGO_TARGET_DIR=$W/target
mkdir -p $CARGO_HOME; printf '[source.crates-io]\nreplace-with="v"\n[source.v]\ndirectory="%s"\n' $W/vendor > $CARGO_HOME/config.toml
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER=$BIN/aarch64-linux-android35-clang RUSTC_BOOTSTRAP=1 CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS=-Zbranch-protection=bti
cargo build --release -p aurora-speaker-tuning -p sgv2-render 2>&1 | tail -15
# For Rust, Android is not "linux", and Aurora's code leaves its Linux half out there. It is the same kernel.
grep -rlE 'target_os = "linux"|std::os::linux::' crates --include=*.rs | xargs sed -i 's/target_os = "linux"/any(target_os = "linux", target_os = "android")/g; s/std::os::linux::/std::os::android::/g'
CARGO_PROFILE_RELEASE_PANIC=abort cargo build --release --target aarch64-linux-android -p sgv2-lv2 -p sgv2-supervisor 2>&1 | tail -25
ls -la $W/target/release/aurora-speaker-tuning $W/target/aarch64-linux-android/release/*.so
$BIN/llvm-readelf -d $W/target/aarch64-linux-android/release/libsgv2_lv2.so | grep NEEDED

# Our own: the plugin that connects them to Android, and the starter with the silent hardware test.
O=$G/speaker/out; mkdir -p $O; CC=$BIN/aarch64-linux-android35-clang; L=/home/builder/gb/legacy-audio; T=$L/tinyalsa; F="-O2 -Wall -Wextra -Wno-unused-parameter -I$T/include"
$CC $F -fPIC -fvisibility=hidden -shared -o $O/libmacspk.so $G/speaker/macspk.c -Wl,-soname,libmacspk.so -Wl,-z,nodelete -L$L -ltinyalsav2 -llog -ldl -lm
# The same for the microphones.
$CC $F -fPIC -fvisibility=hidden -shared -o $O/libmacmic.so $G/speaker/macmic.c -Wl,-soname,libmacmic.so -L$L -ltinyalsav2 -llog -ldl -lm
$CC $F -o $O/inq-speakerguard $G/speaker/inq-speakerguard.c $T/src/pcm.c $T/src/pcm_hw.c $T/src/snd_card_plugin.c $T/src/limits.c $T/src/mac_card.c -llog -lm
cp $W/target/aarch64-linux-android/release/libsgv2_lv2.so $W/target/aarch64-linux-android/release/speakerguardd $O/
$BIN/llvm-readelf -d $O/libmacspk.so | grep -q NODELETE || { echo "libmacspk.so could be unloaded under its threads"; exit 1; }
! grep -q 'runs on Linux only' $O/speakerguardd && grep -q 'Speaker Protection' $O/libsgv2_lv2.so || { echo "Aurora's Linux half is missing from the Android build"; exit 1; }
$BIN/llvm-strip $O/*; ls -la $O; for f in $O/*; do echo $f; $BIN/llvm-readelf -d $f | grep NEEDED; done; echo SG_OK
