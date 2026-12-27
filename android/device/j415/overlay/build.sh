#!/bin/bash
# gb/overlay.sh: builds our two overlays (SettingsProviderMac: device name, FrameworkMac: sound to a screen), signed with our release key.
set -e
GB=/home/builder/gb; A=/home/builder/aosp17
export PATH=$A/out/host/linux-x86/bin:$A/prebuilts/jdk/jdk21/linux-x86/bin:$PATH
T=$(mktemp -d); trap 'rm -rf $T' EXIT
for N in SettingsProviderMac FrameworkMac SystemUIMacNoBattery SetupWizardMacNoBattery SettingsMacNoBattery; do
O=$GB/src/device/inquiline/j415/overlay/$N; rm -f $T/*
aapt2 compile --dir $O/res -o $T/r.zip
aapt2 link -I $A/prebuilts/sdk/37.0/system/android.jar --manifest $O/AndroidManifest.xml --min-sdk-version 34 --target-sdk-version 36 --no-resource-deduping --no-resource-removal -o $T/u.apk $T/r.zip
zipalign -f 4 $T/u.apk $T/a.apk
apksigner sign --key $GB/keys/container.pk8 --cert $GB/keys/container.x509.pem --min-sdk-version 34 --out $T/o.apk $T/a.apk
apksigner verify --min-sdk-version 34 --print-certs $T/o.apk | grep -m1 DN
install -m 644 $T/o.apk $GB/src/work/guest/overlay/$N.apk
done
