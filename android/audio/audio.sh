#!/bin/bash
# Inquiline Native: MacBook audio APEX.
# Base: com.android.hardware.audio built from AOSP 17 source (hardware/interfaces, with
# src/aosp-patches/audio-hal.patch). Added: tinyalsa with plugins, the libmacspk speaker plugin,
# macjack. Output: src/work/guest/audio/com.android.hardware.audio.apex
set -e
GB=/home/builder/gb; A=/home/builder/aosp17; M=$GB/legacy-audio; H=$A/out/host/linux-x86/bin
BASE=$A/out/target/product/j415/vendor/apex/com.android.hardware.audio.apex
M4=/home/builder/gb-m4; SP=$M4/speaker/out; REPACK=1
OUT=$M4/out/kit/guest/audio/com.android.hardware.audio.apex
S=$(mktemp -d /tmp/gbaudio.XXXX); trap 'rm -rf "$S"' EXIT
# 0. HAL APEX from source (product device/inquiline/j415, kept in $GB/src/device)
#    REPACK=1: nothing in the sources changed, reuse the HAL APEX that is already built.
if [ -z "$REPACK" ]; then
mkdir -p $A/device/inquiline; rsync -rc --delete $GB/src/device/inquiline/j415/ $A/device/inquiline/j415/  # -c: only changed files get a new mtime, so Soong does not re-analyze
( cd $A; source build/envsetup.sh >/dev/null; lunch inquiline_j415-cp3a-userdebug >/dev/null 2>&1
  m com.android.hardware.audio apexer avbtool soong_zip zipalign apksigner > $GB/audio-build.log 2>&1 ) || { echo HAL BUILD FAILED; tail -20 $GB/audio-build.log; exit 1; }
fi
# 1. native pieces: speaker and microphone plugins, tinyalsa with plugins (src tpatch.py), macjack.
#    Built by legacy-audio/build.sh
for f in libsndcardparser.so libtinyalsav2.so macjack; do [ -s $M/$f ] || { echo "missing $f"; exit 1; }; done
cd $S
# 2. unpack the source-built APEX
mkdir z root; (cd z; unzip -q $BASE)
file z/apex_payload.img
E=$GB/src/work/ws/experiments/erofs-utils/1.9.4/bin
if file z/apex_payload.img | grep -q EROFS; then $E/fsck.erofs --extract=$S/root z/apex_payload.img >/dev/null; else $H/debugfs -R "rdump / $S/root" z/apex_payload.img >/dev/null 2>&1; fi
rm -rf root/lost+found
echo "base bin/hw:"; ls root/bin/hw
# 3. MacBook additions
cp $SP/{libmacspk,libmacmic,libsgv2_lv2}.so root/lib64/   # Aurora Silicon speakerguardd plugins, hosted by libmacspk (speakers) and libmacmic (microphones)
cp $M4/micns/out/libmacns.so root/lib64/   # Google's noise suppressor and the desktop panel's switch for it (micns/build.sh)
cp $M/{libsndcardparser,libtinyalsav2}.so root/lib64/
cp $M/macjack root/bin/hw/android.hardware.audio.macjack
cat >> root/etc/android.hardware.audio.service-aidl.example.rc <<'RC'

# MacBook headphone jack: codec mixer setup (AsahiLinux UCM values).
service vendor.macjack /apex/com.android.hardware.audio/bin/hw/android.hardware.audio.macjack
    class hal
    user audioserver
    group audio
    oneshot
RC
cat > fc <<'FC'
(/.*)?                          u:object_r:vendor_file:s0
/apex_manifest\.pb              u:object_r:vendor_apex_metadata_file:s0
/etc(/.*)?                      u:object_r:vendor_configs_file:s0
/bin/hw/android\.hardware\.audio\..*  u:object_r:hal_audio_default_exec:s0
FC
cp root/apex_manifest.pb manifest.pb 2>/dev/null || cp z/apex_manifest.pb manifest.pb; rm -f root/apex_manifest.pb
( cd root; echo "/ 1000 1000 0755"; echo "/apex_manifest.pb 1000 1000 0644"; find . -mindepth 1 | sed 's|^\./||' | sort | while read f; do if [ -d "$f" ] || [ "${f#bin/}" != "$f" ]; then echo "/$f 0 2000 0755"; else echo "/$f 1000 1000 0644"; fi; done ) > canned
# 4. pack + sign (own APEX key; APK signature with our release key, gb/keys)
PATH=$H:$PATH $H/apexer --payload_only --payload_type image --manifest manifest.pb --file_contexts fc --key $M/macbook_apex.pem --canned_fs_config canned --apexer_tool_path $H --force root payload.img
$H/avbtool extract_public_key --key $M/macbook_apex.pem --output z/apex_pubkey
cp payload.img z/apex_payload.img; rm -rf z/META-INF
F=""; for f in apex_payload.img apex_pubkey apex_manifest.pb apex_build_info.pb AndroidManifest.xml resources.arsc assets/NOTICE.html.gz; do [ -e z/$f ] && F="$F -f z/$f"; done
# PackageManager refuses a compressed resources.arsc; on a fresh install (no parse cache yet) that
# stops Android from starting.
$H/soong_zip -o unsigned.apex -C z -s apex_payload.img -s resources.arsc $F
$H/zipalign -f -p 4096 unsigned.apex aligned.apex
# PackageManager scans vendor APEXes and requires an APK v2 signature: align first, then sign
# (v1+v2, alignment kept); nothing may touch the zip after signing.
J=$A/prebuilts/jdk/jdk21/linux-x86/bin/java; SG=$A/out/host/linux-x86/framework/apksigner.jar
$J -jar $SG sign --key $GB/keys/container.pk8 --cert $GB/keys/container.x509.pem --min-sdk-version 33 --v1-signing-enabled true --v2-signing-enabled true --v3-signing-enabled false --alignment-preserved --out signed.apex aligned.apex
$J -jar $SG verify -v signed.apex | grep -E 'Verified using v[12]'
$H/zipalign -c -p 4096 signed.apex
mkdir -p $(dirname $OUT); echo "in it:"; ls root/lib64 | grep -E "mac|sgv2"; ls root/bin/hw; cp signed.apex $OUT
ls -la $OUT; echo AUDIO_OK
