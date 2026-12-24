#!/bin/bash
# build.sh <zip>: build, bundle the install engine, sign. Output: "Inquiline Native.app" and the zip.
# build.sh --release: the same with Apple's secure timestamps, then notarized by Apple and packed as
# "Inquiline-Native-<version>-arm64.dmg" (notarized too). It publishes nothing.
set -eo pipefail
cd "$(dirname "$0")"
TS=--timestamp=none; RELEASE=; [ "$1" = --release ] && { TS=--timestamp; RELEASE=1; shift; }
ID=${SIGN_ID:-$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)}  # the Developer ID in the Keychain
APP="Inquiline Native.app"; E="$APP/Contents/Resources/engine"; I=installer/inquiline-native
swiftc -O -target arm64-apple-macos14.0 -parse-as-library main.swift Remover.swift Plan.swift MacSpace.swift \
  Download.swift Device.swift AppleFiles.swift Engine.swift Updates.swift \
  -F Frameworks -framework Sparkle -Xlinker -rpath -Xlinker @executable_path/../Frameworks -o "$APP/Contents/MacOS/InquilineNative"
# The icon: Inquiline's own.
cp AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"
cp Info.plist "$APP/Contents/Info.plist"; cp Licenses.txt "$APP/Contents/Resources/Licenses.txt"
# A test update (make-test-update.sh) is numbered after the release, 2.1, 2.2..., so the next release still updates it.
[ -z "$TEST_BUILD" ] || /usr/libexec/PlistBuddy -c "Set CFBundleVersion $TEST_BUILD" "$APP/Contents/Info.plist"
# Engine: Python + our tools (tools/build-macos-tools.sh), installer core, vendor kit (gb/kit.sh on ASUS).
rm -rf "$E"; mkdir -p "$E"
cp -R $I/tools/out/python $I/tools/out/bin "$E/"
rsync -a --exclude __pycache__ --exclude tests $I/core/ "$E/core/"
rsync -a $I/kit/ "$E/kit/"
# The kit's identity: everything that ends up in Android. When it changes, installed Androids are offered an update.
# Nothing of our development setup may ever be in a build.
if grep -rnIiE "adb_keys|gbnet\.sh|start gbnet|typepermissive|u:r:shell:s0.*gbhci" "$E/kit" "$E/core/inqnative" --include='*.cil' --include='*.rc' --include='mica_graphics_port.py' ||
   [ -e "$E/kit/guest/gbnet/adb_keys" ] || LC_ALL=C grep -qa "GBLOG uptime" "$E/kit/boot/Image"; then
  echo "development parts in the kit" >&2; exit 1
fi
BUILD=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$APP/Contents/Info.plist")
ID_=$( { (cd "$E/kit" && find . -type f ! -name version.json ! -name reference-vendor.sha256 ! -name excluded.txt | LC_ALL=C sort | tr '\n' '\0' | xargs -0 shasum -a 256)
  (cd "$E/core/inqnative" && shasum -a 256 assemble.py boot.py initrd.py sepolicy.py); } | shasum -a 256 | cut -c1-16)
echo "{\"id\": \"$ID_\", \"build\": $BUILD}" > "$E/kit/version.json"; cat "$E/kit/version.json"
# Sparkle (updates of the app itself); its helpers are signed in the order its documentation gives.
rm -rf "$APP/Contents/Frameworks"; mkdir -p "$APP/Contents/Frameworks"
ditto Frameworks/Sparkle.framework "$APP/Contents/Frameworks/Sparkle.framework"
SP="$APP/Contents/Frameworks/Sparkle.framework"
codesign -s "$ID" -o runtime $TS --force "$SP/Versions/B/XPCServices/Installer.xpc"
codesign -s "$ID" -o runtime $TS --force --preserve-metadata=entitlements "$SP/Versions/B/XPCServices/Downloader.xpc"
codesign -s "$ID" -o runtime $TS --force "$SP/Versions/B/Autoupdate"
codesign -s "$ID" -o runtime $TS --force "$SP/Versions/B/Updater.app"
codesign -s "$ID" -o runtime $TS --force "$SP"
# Sign every Mach-O inside, then the app (hardened runtime).
find "$E" -type f -print0 | while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q Mach-O; then codesign -s "$ID" -o runtime $TS --force "$f" 2>/dev/null; fi
done
codesign -s "$ID" -o runtime $TS --force "$APP"
codesign --verify --deep --strict "$APP" && echo SIGNED
du -sh "$APP"
if [ -n "$RELEASE" ]; then
  V=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' Info.plist); DMG="build/Inquiline-Native-$V-arm64.dmg"
  mkdir -p build; rm -f "$DMG" build/notarize.zip
  ditto -c -k --keepParent "$APP" build/notarize.zip
  xcrun notarytool submit build/notarize.zip --keychain-profile inquiline-notary --wait; rm -f build/notarize.zip
  xcrun stapler staple "$APP"
  D=$(mktemp -d); ditto "$APP" "$D/$APP"; ln -s /Applications "$D/Applications"
  hdiutil create -quiet -volname "Inquiline Native" -srcfolder "$D" -fs HFS+ -format ULFO "$DMG"; rm -rf "$D"
  codesign --force --sign "$ID" --timestamp "$DMG"
  xcrun notarytool submit "$DMG" --keychain-profile inquiline-notary --wait
  xcrun stapler staple "$DMG"; ls -la "$DMG"
elif [ -n "$1" ]; then
  rm -f "$1"; ditto -c -k --keepParent "$APP" "$1"; ls -la "$1"
fi
