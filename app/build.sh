#!/bin/bash
# build.sh <zip>: builds the app on Aurora's installer, packs our engine and drivers, signs.
# Output: "Inquiline Native.app" and the zip.
# build.sh --release: the same with Apple's secure timestamps, then notarized by Apple and packed as
# "Inquiline-Native-<version>-arm64.dmg" (notarized too). It publishes nothing.
#
# Aurora's installer stays as it is: a copy of its macOS folder (AURORA) gets our name, icon and catalog key and
# builds the service that installs, the Recovery window and our own window over them.
# CATALOG_KEY: the Ed25519 key that signs our package for Aurora's installer (with its .pub next to it).
set -eo pipefail
cd "$(dirname "$0")"
TS=--timestamp=none; RELEASE=; [ "$1" = --release ] && { TS=--timestamp; RELEASE=1; shift; }
ID=${SIGN_ID:-$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)}  # the Developer ID in the Keychain
TEAM=$(sed -n 's/.*(\([A-Z0-9]\{10\}\))$/\1/p' <<<"$ID"); [ -n "$TEAM" ] || { echo "no Developer ID"; exit 1; }
AURORA=${AURORA:-../aurora-installer/macOS}
[ -f "${CATALOG_KEY:?the key that signs the package}" ] || exit 1
APP="Inquiline Native.app"; C="$APP/Contents"; R="$C/Resources"; I=installer/inquiline-native
W=$PWD/build/aurora; M=$W/macOS; E=$W/engine; APPID=org.inquiline.native; HELPER=$APPID.helper; DECODER=$APPID.restore-image
VERSION=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' Info.plist)
BUILD=${TEST_BUILD:-$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' Info.plist)}   # a test update is 2.1, 2.2...
export AURORA_FLAVOUR=inquiline SPARKLE_DIR=$PWD/Frameworks
sign() { codesign -s "$ID" -o runtime $TS --force "$@"; }

# 1. Aurora's installer with our name.
mkdir -p "$M"
rsync -a --delete --exclude '.build*' --exclude /Release --exclude /Tests --exclude /Packaging/identity.conf "$AURORA/" "$M/"
mkdir -p "$M/Release" "$M/Tests"; cp "${CATALOG_KEY%.*}.pub" "$M/Release/trust-root.ed25519.pub"
rsync -a "$AURORA/Tests/" "$M/Tests/"
value() { sed -i '' "s|^$1=.*|$1=\"$2\"|" "$W/identity.conf"; grep -q "^$1=\"$2\"$" "$W/identity.conf"; }
cp "$AURORA/Packaging/identity.conf" "$W/identity.conf"
value INSTALLER_APP_NAME "Inquiline Native"; value INSTALLER_FILE_STEM Inquiline-Native; value INSTALLER_LEGACY_APP_NAME "Inquiline Native"
value INSTALLER_APP_IDENTIFIER $APPID; value INSTALLER_HELPER_IDENTIFIER $HELPER; value INSTALLER_RESTORE_IMAGE_IDENTIFIER $DECODER
value INSTALLER_PKG_IDENTIFIER $APPID.pkg; value INSTALLER_TEAM_ID "$TEAM"
value INSTALLER_TRUST_ROOT_FINGERPRINT "sha256:$(shasum -a 256 "$M/Release/trust-root.ed25519.pub" | cut -d' ' -f1)"
value INSTALLER_PUBLIC_BASE https://github.com/inquiline-app/inquiline-native; value INSTALLER_STREAM_PATH releases
value INSTALLER_GITHUB_RELEASE_REPO inquiline-app/inquiline-native
cmp -s "$W/identity.conf" "$M/Packaging/identity.conf" || cp "$W/identity.conf" "$M/Packaging/identity.conf"   # untouched when equal: no rebuild
cp AppIcon.icns "$M/Packaging/AuroraInstaller.icns"
sips -s format png -z 1024 1024 AppIcon.icns --out "$M/Recovery/Resources/AuroraLogo.png" >/dev/null
echo '"CFBundleDisplayName" = "Inquiline Native";' > "$M/Recovery/Resources/en.lproj/InfoPlist.strings"
sed -i '' -E 's:(CFBundle(Display)?Name</key><string>)Aurora Installer:\1Inquiline Native:' "$M/Recovery/build-app.sh"

# 2. The Recovery window, our window, and the service with who may use it sealed inside.
rm -rf "$W/recovery"; "$M/Recovery/build-app.sh" recovery "$W/recovery" > "$W/recovery.log" 2>&1 || { tail -30 "$W/recovery.log"; exit 1; }
CLIENT="anchor apple generic and identifier \"$APPID\" and certificate leaf[subject.OU] = \"$TEAM\""
HELPER_REQ="anchor apple generic and identifier \"$HELPER\" and certificate leaf[subject.OU] = \"$TEAM\""
rm -rf "$W/plists"; mkdir "$W/plists"; "$M/Packaging/helper-plists" "$W/plists" "$BUILD" "$VERSION" "$CLIENT" >/dev/null
# Test packages keep what they read from Apple (TestRangeStore.swift); a release has no such code.
if [ -n "$TEST_BUILD" ]; then export INQUILINE_TEST_KEEP=1; else unset INQUILINE_TEST_KEEP; fi
SW=(xcrun swift build --package-path "$M" -c release)
"${SW[@]}" --product InquilineNative
"${SW[@]}" --product AuroraAppleInstallerHelper -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$W/plists/helper-info.plist" \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __launchd_plist -Xlinker "$W/plists/helper-launchd.plist"
BIN=$("${SW[@]}" --show-bin-path)

# 3. Engine: Python + our tools (tools/build-macos-tools.sh), installer core, vendor kit (gb/kit.sh on ASUS).
rm -rf "$E"; mkdir -p "$E"
cp -R $I/tools/out/python $I/tools/out/bin "$E/"
rsync -a --exclude __pycache__ --exclude tests $I/core/ "$E/core/"
rsync -a $I/kit/ "$E/kit/"
# A test build takes Android from recovery-server.py where that runs, instead of downloading it again (core/inqnative/__main__.py).
[ -z "$TEST_BUILD" ] || echo http://127.0.0.1:8744/recovery.zip > "$E/core/test-source"
# Nothing of our development setup may ever be in a build.
[ -n "$TEST_BUILD" ] || [ ! -e "$E/kit/boot/show-log" ] || { echo "kit/boot/show-log is for test updates only"; exit 1; }
if grep -rnIiE "adb_keys|gbnet\.sh|start gbnet|typepermissive|u:r:shell:s0.*gbhci" "$E/kit" "$E/core/inqnative" --include='*.cil' --include='*.rc' --include='mica_graphics_port.py' ||
   [ -e "$E/kit/guest/gbnet/adb_keys" ] || LC_ALL=C grep -qa "GBLOG uptime" "$E/kit/boot/Image"; then
  echo "development parts in the kit" >&2; exit 1
fi
# The kit's identity: everything that ends up in Android. When it changes, installed Androids are offered an update.
ID_=$( { (cd "$E/kit" && find . -type f ! -name version.json | LC_ALL=C sort | tr '\n' '\0' | xargs -0 shasum -a 256)
  (cd "$E/core/inqnative" && shasum -a 256 assemble.py boot.py devicetree.py initrd.py sepolicy.py speaker.py stage2.py)
  (cd "$E/core/aurora" && find . -type f | LC_ALL=C sort | tr '\n' '\0' | xargs -0 shasum -a 256); } | shasum -a 256 | cut -c1-16)
ANDROID=$(cd "$E/core" && python3 -B -c 'from inqnative import google; print(google.pins.GOOGLEBOOK["zip_sha256"])')
echo "{\"id\": \"$ID_\", \"build\": $BUILD, \"version\": \"$VERSION\", \"android\": \"$ANDROID\"}" > "$E/kit/version.json"; cat "$E/kit/version.json"
find "$E" -type f -print0 | while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q Mach-O; then sign "$f" 2>/dev/null; fi
done
rm -rf "$W/release"
python3 -B $I/tools/aurora_release.py --macos "$M" --kit "$E/kit" --engine "$E" --stage1 "$I/stage1" --icon AppIcon.icns \
  --key "$CATALOG_KEY" --version "$VERSION.0" --output "$W/release"

# 4. The app.
rm -rf "$APP"; mkdir -p "$C/MacOS" "$C/Helpers" "$C/Library/LaunchServices" "$C/Frameworks" "$R/RecoveryTemplate"
cp "$BIN/InquilineNative" "$C/MacOS/InquilineNative"; cp "$BIN/AuroraAppleInstallerHelper" "$C/Library/LaunchServices/$HELPER"
python3 "$M/RestoreImage/verify-build.py" >/dev/null; cp "$M/RestoreImage/bin/omarchy-restore-image" "$C/Helpers/"
strip -S -x "$C/MacOS/InquilineNative" "$C/Library/LaunchServices/$HELPER"
cp Info.plist "$C/Info.plist"; cp AppIcon.icns Licenses.txt "$R/"; cp "$M/RestoreImage/LICENSE" "$R/omarchy-restore-image.LICENSE"
cp "$E/kit/version.json" "$R/kit-version.json"
/usr/libexec/PlistBuddy -c "Set CFBundleVersion $BUILD" "$C/Info.plist"
plutil -replace SMPrivilegedExecutables -json "{\"$HELPER\":$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$HELPER_REQ")}" "$C/Info.plist"
plutil -replace AuroraOfflineBundle -bool true "$C/Info.plist"
ditto "$W/recovery/Aurora Installer.app" "$R/RecoveryTemplate/Aurora Installer.app"
mkdir "$R/Release"; cp "$W/release/release.json" "$W/release/trust-root.ed25519.pub" "$R/Release/"; cp -R "$W/release/Profiles" "$R/Release/"
python3 "$M/Packaging/bundle-offline-artifacts.py" "$W/release/Profiles/android-desktop/catalog.json" "$W/release/offline-artifacts" "$R/Artifacts"
chmod -R u+w,a+rX "$APP"
# Sparkle (updates of the app itself); its helpers are signed in the order its documentation gives.
ditto Frameworks/Sparkle.framework "$C/Frameworks/Sparkle.framework"
SP="$C/Frameworks/Sparkle.framework"
sign "$SP/Versions/B/XPCServices/Installer.xpc"
sign --preserve-metadata=entitlements "$SP/Versions/B/XPCServices/Downloader.xpc"
sign "$SP/Versions/B/Autoupdate"; sign "$SP/Versions/B/Updater.app"; sign "$SP"
sign "$R/RecoveryTemplate/Aurora Installer.app"
[ "$("$R/RecoveryTemplate/Aurora Installer.app/Contents/MacOS/OmarchyRecovery" --build-mode)" = recovery ]
sign --identifier $DECODER "$C/Helpers/omarchy-restore-image"
sign --identifier $HELPER "$C/Library/LaunchServices/$HELPER"
sign "$APP"
codesign --verify --deep --strict "$APP"
codesign --verify --strict -R="$HELPER_REQ" "$C/Library/LaunchServices/$HELPER"; codesign --verify --strict -R="$CLIENT" "$APP"; echo SIGNED
du -sh "$APP"
if [ -n "$RELEASE" ]; then
  DMG="build/Inquiline-Native-$VERSION-arm64.dmg"
  rm -f "$DMG" build/notarize.zip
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
