# Third-party software

Inquiline Native's own code is licensed under the [Apache License 2.0](LICENSE). It includes the software below, under their own licenses. The license texts are in [Licenses.txt](app/Licenses.txt), and in the app at `Inquiline Native.app/Contents/Resources/Licenses.txt`.

Google's Android image and Apple's files are not included: the app downloads them from Google and Apple onto your Mac.

## Source code

What we change in the projects below is in this repository. For the parts under the GPL or LGPL, **every release has the complete corresponding source code attached** (`Inquiline-Native-<version>-sources.tar`), with our changes applied and the configuration used.

## In the Mac app

| Component | Version | License | Source | Changes |
|---|---|---|---|---|
| [Sparkle](https://sparkle-project.org) | 2.10.1 | MIT, with parts under other permissive licenses | <https://github.com/sparkle-project/Sparkle> | none |
| [Asahi Linux installer](https://github.com/AsahiLinux/asahi-installer) | see `installer/core/asahi/UPSTREAM` | MIT | <https://github.com/AsahiLinux/asahi-installer> | `installer/core/asahi` |
| [gbos-vm](https://github.com/skylartaylor/gbos-vm) image scripts | 3b08ed2 | MIT, © 2026 Skylar Taylor-Barrick | <https://github.com/skylartaylor/gbos-vm> | `installer/vendor-scripts` |
| [CPython](https://www.python.org), built by python-build-standalone | 3.13.18 | PSF-2.0 | <https://github.com/astral-sh/python-build-standalone> | none |
| [lz4](https://github.com/lz4/lz4) | 1.10.0 | BSD-2-Clause; the `lz4` program GPL-2.0-or-later | <https://github.com/lz4/lz4> | none |
| [erofs-utils](https://git.kernel.org/pub/scm/linux/kernel/git/xiang/erofs-utils.git) | 1.9.4 | GPL-2.0-or-later | as linked | none |
| [e2fsprogs](https://e2fsprogs.sourceforge.net) | 1.47.4 | GPL-2.0 | <https://mirrors.edge.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/> | none |
| secilc, libsepol (Android's) | f43d51b | BSD-2-Clause, LGPL-2.1-or-later | <https://android.googlesource.com/platform/external/selinux> | none |

## Startup

| Component | Version | License | Source | Changes |
|---|---|---|---|---|
| [Linux](https://www.kernel.org), Asahi's | asahi-7.2.12-3 | GPL-2.0-only | <https://github.com/AsahiLinux/linux> | `kernel/inquiline.patch`, `kernel/config` |
| [m1n1](https://github.com/AsahiLinux/m1n1) | v2.0.1-4-g1c6e5d89 | MIT, with parts under other licenses | <https://github.com/AsahiLinux/m1n1> | `boot/m1n1.patch` |
| [U-Boot](https://github.com/AsahiLinux/u-boot), Asahi's | b33034a | GPL-2.0-or-later | <https://github.com/AsahiLinux/u-boot> | `boot/u-boot.patch`, `boot/build.sh` |

## Added to Android

| Component | Version | License | Source | Changes |
|---|---|---|---|---|
| [Mesa](https://mesa3d.org) (Asahi, Honeykrisp) | 26.2.4 | MIT | <https://gitlab.freedesktop.org/mesa/mesa> | `android/mesa` |
| [libdrm](https://gitlab.freedesktop.org/mesa/drm) | 2.4.133 | MIT | <https://gitlab.freedesktop.org/mesa/drm> | none |
| Android's audio service | Android 17 | Apache-2.0 | <https://android.googlesource.com> | `android/audio` |
| Android's virtual-device services: Bluetooth, KeyMint, Gatekeeper, boot control, DRM composer | CI build 16373615 | Apache-2.0 | <https://android.googlesource.com> | none; Gatekeeper is signed with our key |
| [minigbm](https://chromium.googlesource.com/chromiumos/platform/minigbm) | as in that build | BSD-3-Clause | <https://android.googlesource.com/platform/external/minigbm> | none |
| Camera service (AOSP's external camera provider) | Android 17 | Apache-2.0 | <https://android.googlesource.com> | `android/camera`, `android/device/j415/camera` |
| Sensors service (AOSP example) | Android 17 | Apache-2.0 | <https://android.googlesource.com> | `android/device/j415/sensors` |
| [speakersafetyd](https://github.com/AsahiLinux/speakersafetyd) | 2.0.1 | MIT | <https://github.com/AsahiLinux/speakersafetyd> | `android/audio/speakersafetyd-main.rs` |
| [asahi-audio](https://github.com/AsahiLinux/asahi-audio) speaker filters | 4.2 | MIT | <https://github.com/AsahiLinux/asahi-audio> | converted for Android: `android/audio/ir_j415.h`, `android/audio/ir_j313.h` |
| [triforce](https://github.com/chadmed/triforce) microphone filter, © James Calligeros | c109cae | GPL-2.0-or-later | <https://github.com/chadmed/triforce> | rewritten in C: `android/audio/macmic.c`, under the same license |
| [alsa-lib](https://www.alsa-project.org) | 1.2.14 | LGPL-2.1-or-later | <https://www.alsa-project.org/files/pub/lib/> | none; a separate dynamic library |
| [tinyalsa](https://github.com/tinyalsa/tinyalsa) | as in Android 17 | BSD-3-Clause | <https://android.googlesource.com/platform/external/tinyalsa_new> | plugins switched on and put first: `android/audio/tinyalsa-plugins.py` |
