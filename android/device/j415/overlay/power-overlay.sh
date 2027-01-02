#!/bin/bash
# gb/power-overlay.sh: the PowerMac overlay for every chip, signed with our release key. Output: src/work/guest/overlay/power/<chip>.apk
set -e
GB=$HOME/gb; A=$HOME/aosp17; O=$GB/src/device/inquiline/j415/overlay/PowerMac; OUT=$GB/src/work/guest/overlay/power
export PATH=$A/out/host/linux-x86/bin:$A/prebuilts/jdk/jdk21/linux-x86/bin:$PATH
T=$(mktemp -d); trap 'rm -rf $T' EXIT
python3 $GB/power_profile.py $HOME/gb-m4/k3/arch/arm64/boot/dts/apple $T/xml
rm -rf $OUT; mkdir -p $OUT
for d in $T/xml/*/; do C=$(basename $d); rm -rf $T/res $T/*.zip $T/*.apk; mkdir -p $T/res/xml; cp $d/power_profile.xml $T/res/xml/
aapt2 compile --dir $T/res -o $T/r.zip
aapt2 link -I $A/prebuilts/sdk/37.0/system/android.jar --manifest $O/AndroidManifest.xml --min-sdk-version 34 --target-sdk-version 36 --no-resource-deduping --no-resource-removal -o $T/u.apk $T/r.zip
zipalign -f 4 $T/u.apk $T/a.apk
apksigner sign --key $GB/keys/container.pk8 --cert $GB/keys/container.x509.pem --min-sdk-version 34 --out $T/o.apk $T/a.apk
apksigner verify --min-sdk-version 34 $T/o.apk
install -m 644 $T/o.apk $OUT/$C.apk
done
ls -la $OUT
