#!/bin/sh
# SPDX-License-Identifier: MIT

set -e

DISTRO="##DISTRO##"
VGID="##VGID##"
PREBOOT="##PREBOOT##"
MACOS="##MACOS##"
OWNER=##OWNER##

self="$0"
cd "${self%%step2.sh}"

system_dir="$(cd ../../../; pwd)"
os_name="${system_dir##*/}"

# clear
printf '\033[2J\033[H'

echo "$DISTRO installer (second step)"
echo
echo "VGID: $VGID"
echo "System volume: $system_dir"
echo

BOLD="$(printf '\033[1m')"
RST="$(printf '\033[m')"

# A new volume that was never blessed has no local policy yet: bputil fails. Treat that like
# "not paired" (below), so bless creates the policy instead of the script stopping here.
bputil -d -v "$VGID" >/tmp/bp.txt 2>&1 || true

if ! grep -q ': Paired' /tmp/bp.txt; then
    echo "Your system did not boot into the correct recoveryOS."
    echo
    echo "Each OS in your machine comes with its own copy of recoveryOS."
    echo "In order to complete the installation, we need to boot into"
    echo "the brand new recoveryOS that matches the OS which you are"
    echo "installing. The final installation step cannot be completed from"
    echo "a different recoveryOS."
    echo
    echo "Normally this should happen automatically after the initial"
    echo "installer sets up your new OS as the default boot option,"
    echo "but it seems something went wrong there. Let's try that again."
    echo
    echo "Press enter to continue."
    read

    while ! bless --setBoot --mount "$system_dir"; do
        echo
        echo "bless failed. Did you mistype your password?"
        echo "Press enter to try again."
        read
    done

    echo
    echo "Phew, hopefully that fixed it!"
    echo
    echo "Your system will now shut down. Once the screen goes blank,"
    echo "please wait 10 seconds, then press the power button and do not"
    echo "release it until you see the 'Entering startup options...'"
    echo "message, then select '$os_name' again."
    echo
    echo "Press enter to shut down your system."
    read
    shutdown -h now
    exit 1
fi

if ! grep -q 'one true recoveryOS' /tmp/bp.txt; then
    echo "Your system did not boot in One True RecoveryOS (1TR) mode."
    echo
    echo "To finish the installation, the system must be in this special"
    echo "mode. Perhaps you forgot to hold down the power button, or"
    echo "momentarily released it at some point?"
    echo
    echo "Note that tapping and then pressing the power button again will"
    echo "allow you to see the boot picker screen, but you will not be"
    echo "in the correct 1TR mode. You must hold down the power button"
    echo "in one continuous motion as you power on the machine."
    echo
    echo "Your system will now shut down. Once the screen goes blank,"
    echo "please wait 10 seconds, then press the power button and do not"
    echo "release it until you see the 'Entering startup options...'"
    echo "message, then select '$os_name' again."
    echo
    echo "Press enter to shut down your system."
    read
    shutdown -h now
    exit 1
fi

echo "You will see some messages advising you that you are changing the"
echo "security level of your system. These changes apply only to your"
echo "$DISTRO install, and are necessary to install a third-party OS."
echo
echo "Apple Silicon platforms maintain a separate security level for each"
echo "installed OS, and are designed to retain their security with mixed OSes."
echo "${BOLD}The security level of your macOS install will not be affected.${RST}"
echo
echo "You will be prompted for login credentials two times."
echo "Please enter your macOS credentials (for the macOS that you"
echo "used to run the first step of the installation)."
echo
echo "Press enter to continue."
echo

read

# Inquiline Native: ask once here and use it for bputil and for bless at the end (kmutil can only
# ask by itself). If that fails for any reason, each tool asks as usual.
pass=""
policy_ok=0
if [ -n "$OWNER" ]; then
    tries=0
    while [ $policy_ok = 0 ] && [ $tries -lt 3 ]; do
        tries=$((tries + 1))
        printf 'Password for %s: ' "$OWNER"
        stty -echo; IFS= read -r pass || true; stty echo; echo
        [ -n "$pass" ] || continue
        if bputil -nc -v "$VGID" -u "$OWNER" -p "$pass"; then policy_ok=1; else pass=""; fi
    done
fi

while [ $policy_ok = 0 ] && ! bputil -nc -v "$VGID"; do
    echo
    echo "bputil failed. Did you mistype your password?"
    echo "Press enter to try again."
    read
done

echo
echo

if [ -e "/System/Volumes/iSCPreboot/$VGID/boot" ]; then
    # This is an external volume, and kmutil has a problem with trying to pick
    # up the AdminUserRecoveryInfo.plist from the wrong place. Work around that.
    diskutil mount "$PREBOOT"
    preboot="$(diskutil info "$PREBOOT" | grep "Mount Point" | sed 's, *Mount Point: *,,')"
    cp -R "$preboot/$VGID/var" "/System/Volumes/iSCPreboot/$VGID/"
fi

while ! kmutil configure-boot -c boot.bin --raw --entry-point 2048 --lowest-virtual-address 0 -v "$system_dir"; do
    echo
    echo "kmutil failed. Did you mistype your password?"
    echo "Press enter to try again."
    read
done

echo
echo "Wrapping up..."
echo

mount -u -w "$system_dir"

if [ -e "$system_dir/.IAPhysicalMedia" ]; then
    mv "$system_dir/.IAPhysicalMedia" "$system_dir/IAPhysicalMedia-disabled.plist"
fi

if [ -e "$system_dir/System/Library/CoreServices/SystemVersion-disabled.plist" ]; then
    mv -f "$system_dir/System/Library/CoreServices/SystemVersion"{-disabled,}".plist"
fi

# Inquiline Native: macOS stays the Mac's startup disk; Android starts only when chosen in
# Startup Options (hold the power button). bless asks for the owner's password once more.
if [ -n "$MACOS" ]; then
    macos_dev="$(diskutil info "$MACOS" 2>/dev/null | sed -n 's,^ *Device Node: *,,p')" || true
    echo
    echo "Keeping macOS as the startup disk."
    macos_ok=0
    if [ -n "$macos_dev" ] && [ -n "$pass" ]; then
        if printf '%s' "$pass" | bless --setBoot --device "$macos_dev" --user "$OWNER" --stdinpass; then macos_ok=1; fi
    fi
    pass=""
    tries=0
    while [ $macos_ok = 0 ] && [ -n "$macos_dev" ] && [ $tries -lt 3 ]; do
        if bless --setBoot --device "$macos_dev"; then macos_ok=1; break; fi
        tries=$((tries + 1))
        echo
        echo "bless failed. Did you mistype your password?"
        echo "Press enter to try again."
        read
    done
fi

echo
echo "Installation complete!"
echo
if [ "${macos_ok:-0}" = 1 ]; then
    echo "Your Mac starts in macOS as before."
else
    echo "Android is now the startup disk. To change that, choose Macintosh HD in"
    echo "macOS: System Settings > General > Startup Disk."
    echo
fi
echo "To start Android: once the Mac is off, wait 10 seconds, press and hold the"
echo "power button until startup options appear, and choose $os_name."
echo
echo "Press enter to shut down."
read

shutdown -h now
