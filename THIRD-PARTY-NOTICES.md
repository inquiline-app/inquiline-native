# Third-party software

Inquiline Native's own code is licensed under the [Apache License 2.0](LICENSE). It includes the software below, under their own licenses. The license texts are in [Licenses.txt](app/Licenses.txt), and in the app at `Inquiline Native.app/Contents/Resources/Licenses.txt`.

Google's Android image and Apple's files are not included: the app downloads them from Google and Apple onto your Mac.

## Source code

What we change in the projects below is in this repository. For the parts under the GPL or LGPL, **every release has the complete corresponding source code attached** (`Inquiline-Native-<version>-sources.tar`), with our changes applied and the configuration used.

## In the Mac app

| Component | Version | License | Source | Changes |
|---|---|---|---|---|
| [Sparkle](https://sparkle-project.org) | 2.10.1 | MIT, with parts under other permissive licenses | <https://github.com/sparkle-project/Sparkle> | none |
| [Aurora Silicon installer](https://github.com/aurora-silicon/aurora-installer), from the [Asahi Linux installer](https://github.com/AsahiLinux/asahi-installer) | ea98e86 | MIT | <https://github.com/aurora-silicon/aurora-installer> | `app/aurora-installer.patch` |
| [aurora-speaker-tuning](https://github.com/aurora-silicon/speakerguardd) | e90a629 | MIT | <https://github.com/aurora-silicon/speakerguardd> | none |
| speakerguardd's speaker file converter | e90a629 | MIT | <https://github.com/aurora-silicon/speakerguardd> | `installer/core/aurora/speaker_upgrade` |
| [gbos-vm](https://github.com/skylartaylor/gbos-vm) image scripts | 3b08ed2 | MIT, © 2026 Skylar Taylor-Barrick | <https://github.com/skylartaylor/gbos-vm> | `installer/vendor-scripts` |
| [CPython](https://www.python.org), built by python-build-standalone | 3.13.18 | PSF-2.0 | <https://github.com/astral-sh/python-build-standalone> | none |
| [lz4](https://github.com/lz4/lz4) | 1.10.0 | BSD-2-Clause; the `lz4` program GPL-2.0-or-later | <https://github.com/lz4/lz4> | none |
| [erofs-utils](https://git.kernel.org/pub/scm/linux/kernel/git/xiang/erofs-utils.git) | 1.9.4 | GPL-2.0-or-later | as linked | none |
| [e2fsprogs](https://e2fsprogs.sourceforge.net) | 1.47.4 | GPL-2.0 | <https://mirrors.edge.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/> | none |
| secilc, libsepol (Android's) | f43d51b | BSD-2-Clause, LGPL-2.1-or-later | <https://android.googlesource.com/platform/external/selinux> | none |

## Startup

| Component | Version | License | Source | Changes |
|---|---|---|---|---|
| [Linux](https://www.kernel.org), Aurora Silicon's | 418f778 | GPL-2.0-only | <https://github.com/aurora-silicon/linux> | `kernel/inquiline.patch`, `kernel/config` |
| [Aura](https://github.com/aurora-silicon/aura), from [m1n1](https://github.com/AsahiLinux/m1n1) | 4c14bc6 | GPL-2.0, with parts under MIT and other licenses | <https://github.com/aurora-silicon/aura> | none; its logo is Aurora Silicon's |
| [U-Boot](https://github.com/aurora-silicon/u-boot), Aurora Silicon's | 0a7f046 | GPL-2.0-or-later | <https://github.com/aurora-silicon/u-boot> | `boot/build.sh` |
| [systemd-boot](https://github.com/systemd/systemd) | 255.4-1ubuntu8.19 | LGPL-2.1-or-later | <https://launchpad.net/ubuntu/+source/systemd> | none |

## Added to Android

| Component | Version | License | Source | Changes |
|---|---|---|---|---|
| [Mesa](https://mesa3d.org), Aurora Silicon's | da857cc | MIT | <https://github.com/aurora-silicon/mesa> | `android/mesa` |
| [libdrm](https://gitlab.freedesktop.org/mesa/drm) | 2.4.133 | MIT | <https://gitlab.freedesktop.org/mesa/drm> | none |
| Android's audio service | ad6c3f9 | Apache-2.0 | <https://android.googlesource.com/platform/hardware/interfaces> | `android/audio` |
| Android's DRM composer | 5b367c5 | Apache-2.0 | <https://android.googlesource.com/platform/external/drm_hwcomposer> | `android/display` |
| Android's virtual-device services: Bluetooth, KeyMint, Gatekeeper, boot control | CI build 16373615 | Apache-2.0 | <https://android.googlesource.com> | none; Gatekeeper is signed with our key |
| [minigbm](https://chromium.googlesource.com/chromiumos/platform/minigbm) | as in that build | BSD-3-Clause | <https://android.googlesource.com/platform/external/minigbm> | none |
| Camera service (AOSP's external camera provider) | ad6c3f9 | Apache-2.0 | <https://android.googlesource.com/platform/hardware/interfaces> | `android/camera`, `android/device/j415/camera` |
| Sensors service (AOSP example) | Android 17 | Apache-2.0 | <https://android.googlesource.com> | `android/device/j415/sensors` |
| [speakerguardd](https://github.com/aurora-silicon/speakerguardd) | e90a629 | MIT | <https://github.com/aurora-silicon/speakerguardd> | started by `android/audio/inq-speakerguard.c` |
| [zlib](https://zlib.net), from the Android NDK | r28c | zlib | <https://github.com/madler/zlib> | linked into `android/recorder/inq-recorder.c` |
| [XZ for Java](https://tukaani.org/xz/java.html) | 1.12 | 0BSD | <https://github.com/tukaani-project/xz-java> | none; used by `android/app` |
| [WebRTC](https://webrtc.org) noise suppression | as in Android 17 | BSD-3-Clause | <https://android.googlesource.com/platform/external/webrtc> | used by `android/audio/noise` |
| [FFmpeg](https://ffmpeg.org), video decoders only | 9.0.3 | LGPL-2.1-or-later | <https://ffmpeg.org> | `android/video/v4l2-request.patch`, `android/video/ffmpeg-android.patch` |
| [ffmpeg_codec2](https://github.com/LineageOS/android_external_stagefright-plugins), LineageOS's | as in `android/video/c2` | Apache-2.0 | <https://github.com/LineageOS/android_external_stagefright-plugins> | `android/video/c2` |
| [v4l2_codec2](https://android.googlesource.com/platform/external/v4l2_codec2), the video encoder | as in `android/video/c2` | BSD-3-Clause | <https://android.googlesource.com/platform/external/v4l2_codec2> | `android/video/c2/v4l2_codec2` |
| libchrome, libyuv, minijail, libcap | as in Android 17 | BSD-3-Clause | <https://android.googlesource.com> | none |
| [avd-fw](https://github.com/aurora-silicon/avd-fw), for the video decoder | as published there | MIT | <https://github.com/aurora-silicon/avd-fw> | none |
| [tinyalsa](https://github.com/tinyalsa/tinyalsa) | as in Android 17 | BSD-3-Clause | <https://android.googlesource.com/platform/external/tinyalsa_new> | plugins switched on and put first: `android/audio/tinyalsa-plugins.py` |
