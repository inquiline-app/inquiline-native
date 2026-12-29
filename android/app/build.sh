#!/bin/bash
# build.sh: the Inquiline Native app in Android and its helper, without Gradle.
#   AOSP=<android source tree with its host tools built> NDK=<r28c or newer> KEY=<folder with container.pk8 and .x509.pem> build.sh
set -e; cd "$(dirname "$0")"; O=out; rm -rf $O; mkdir -p $O/classes $O/dex
# The version code always grows: Android then takes the newer one, also over a copy installed by hand.
H=${AOSP:?}/out/host/linux-x86/bin; J=$AOSP/prebuilts/jdk/jdk21/linux-x86/bin; SDK=$AOSP/prebuilts/sdk/37.2/public/android.jar
export PATH=$J:$PATH
aapt2() { "$H/aapt2" "$@"; }
aapt2 compile --dir res -o $O/res.zip
aapt2 link -I $SDK --manifest AndroidManifest.xml --min-sdk-version 37 --target-sdk-version 37 --version-code $(($(date +%s) / 60)) --version-name 1 \
  --java $O/gen -o $O/base.apk $O/res.zip
# xz-java (0BSD) comes from the Android source.
javac -nowarn -Xlint:none --release 21 -cp $SDK -d $O/classes $(find src $O/gen $AOSP/external/xz-java/src/org -name '*.java') 2> $O/javac.log || { cat $O/javac.log; exit 1; }
java -cp $AOSP/prebuilts/r8/r8.jar com.android.tools.r8.D8 --release --min-api 37 --lib $SDK --output $O/dex $(find $O/classes -name '*.class')
cp $O/base.apk $O/u.apk; (cd $O/dex && jar uf ../u.apk classes.dex)
"$H/zipalign" -f -p 4 $O/u.apk $O/a.apk
"$H/apksigner" sign --key ${KEY:?}/container.pk8 --cert $KEY/container.x509.pem --v1-signing-enabled false --out $O/InquilineNative.apk $O/a.apk
"$H/apksigner" verify --min-sdk-version 37 $O/InquilineNative.apk
T=${NDK:?}/toolchains/llvm/prebuilt/linux-x86_64/bin
$T/aarch64-linux-android35-clang -O2 -Wall -Wextra -Werror helper/inq-app-helper.c -o $O/inq-app-helper -llog; $T/llvm-strip $O/inq-app-helper
rm -f $O/{base,u,a}.apk $O/*.idsig $O/res.zip; ls -l $O
