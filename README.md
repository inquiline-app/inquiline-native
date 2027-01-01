<p align="center">
  <img src="docs/images/AppIcon.svg" width="128" alt="Inquiline Native's icon">
</p>

<h1 align="center">Inquiline Native</h1>

<p align="center"><b>Run Googlebook OS natively on Apple Silicon Macs.</b><br>Google's own desktop Android 17, installed next to macOS. Not a custom ROM, not a virtual machine. Not affiliated with Google.</p>

<p align="center">
  <img src="https://img.shields.io/badge/Mac-M1%20to%20M6-lightgrey" alt="Macs with M1 to M6">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue" alt="Apache 2.0 license"></a>
</p>

<p align="center"><a href="https://github.com/inquiline-app/inquiline-native/releases/latest"><b>Download</b></a> · <a href="https://inquiline-app.github.io/inquiline-native/">Website</a> · <a href="https://www.reddit.com/r/Inquiline/">Reddit</a> · <a href="#works-on">Works on</a> · <a href="#before-you-install">Before you install</a> · <a href="#install">How to install</a> · <a href="#what-works">What works</a> · <a href="https://github.com/sponsors/mehmedian">Sponsor</a></p>

<p align="center"><img src="docs/images/android-on-mac.png" width="820" alt="Android 17's desktop running on a MacBook Air: wallpaper, a calendar widget, app folders and the taskbar"></p>

## Works on

These people run it on their Macs and told us. Thank you!

| Mac | Confirmed by | Known issues |
|---|---|---|
| MacBook Neo 13″ (A18 Pro) | [@renbexren](https://github.com/renbexren) ([#5](https://github.com/inquiline-app/inquiline-native/issues/5)) | 5 GHz Wi-Fi may not connect, an external display may stay dark |
| MacBook Air 13″ (M3) | [@GeantW0rld](https://github.com/GeantW0rld) ([#4](https://github.com/inquiline-app/inquiline-native/issues/4)) | |
| MacBook Air 15″ (M2) | [@mehmedian](https://github.com/mehmedian) | |
| MacBook Pro 14″ (M1 Pro) | [@b1t0y](https://github.com/b1t0y) ([#8](https://github.com/inquiline-app/inquiline-native/issues/8)) | |
| MacBook Pro 13″ (M1) | [@xit3a](https://github.com/xit3a) ([#2](https://github.com/inquiline-app/inquiline-native/issues/2)) | The trackpad can freeze |
| MacBook Air 13″ (M1) | [@Nathan1887](https://github.com/Nathan1887) ([#1](https://github.com/inquiline-app/inquiline-native/issues/1)) | |
| Mac mini (M4) | [@mehmedian](https://github.com/mehmedian) | |

**Does it work on yours?** [Open an issue](https://github.com/inquiline-app/inquiline-native/issues/new) and I'll add you.

## What it is

Inquiline Native puts Google's desktop Android on your Mac's disk, beside macOS. It starts on the Mac's own hardware, with no virtual machine in between.

**It's Android for laptops, not a stretched tablet.** Apps open in windows you can move and resize, with a taskbar, and it's made for a keyboard and trackpad.

**It isn't a custom ROM.** The app downloads Google's official Android 17 image from Google's servers and checks it. Google's system stays as it is; only the hardware drivers and the way it starts are ours, so that it runs on a Mac. Google doesn't make or support this Mac version.

One Mac app does it all: it makes room, installs Android, updates its drivers, restarts into it, and removes it again.

If you want Android apps in windows on your Mac desktop, that's [Inquiline](https://github.com/inquiline-app/inquiline).

## Before you install

Installing changes your Mac's disk. Please read this first.

- **Which Macs.** Macs with M1 to M6 and the MacBook Neo. See [Works on](#works-on) for the ones people have confirmed, and [Macs](#macs) for the few that can't be installed yet.
- **Back up your Mac.** Installing makes macOS's part of the disk smaller. Your files stay, but have a backup before you change a disk.
- **You choose the size once.** Android gets at least 32 GB, and the size can't be changed later without installing again.
- **Android's screen lock is weaker than your Mac's.** It isn't backed by a security chip here. Android's data is encrypted, but don't rely on it for sensitive accounts.
- **The Mac may restart once more after you've used Android.** At its next start the Apple logo can appear twice. macOS then opens normally.
- **It isn't a certified Google device.** Some apps, such as banking and streaming apps, may refuse to run.

## Install

You need macOS 15 or later, an administrator's password, and an internet connection. About 8 GB is downloaded.

### On macOS

**1. Get the app.** Download the disk image from [Releases](https://github.com/inquiline-app/inquiline-native/releases), drag **Inquiline Native** onto the Applications folder, and open it. With [Homebrew](https://brew.sh), use `brew install --cask inquiline-app/tap/inquiline-native` instead.

**2. Choose Install.** The app checks your Mac and downloads its startup files from Apple. Nothing on the disk changes yet.

<p align="center"><img src="docs/images/install/1-install.png" width="480" alt="The Inquiline Native window: “Android is not installed”, with an Install button"></p>

**3. Share the disk.** Drag the slider to choose how much space Android gets, choose **Install…**, and enter your Mac password.

<p align="center"><img src="docs/images/install/2-share-disk.png" width="480" alt="A slider shares the disk between macOS, 857 GB, and Android, 137 GB, above the list of steps"></p>

**4. Wait for the steps to finish.** Android is downloaded from Google and written to its part of the disk. Keep the Mac on and plugged in. It may stop responding for up to a minute while macOS makes room; that's normal.

<p align="center"><img src="docs/images/install/3-installing.png" width="480" alt="The list of steps, with a check mark at each finished one"></p>

**5. Shut down.** When the app shows **Finish in Startup Options**, choose **Shut Down…** and wait 10 seconds after the screen goes dark. A restart doesn't work for this step.

<p align="center"><img src="docs/images/install/4-shut-down.png" width="480" alt="The “Finish in Startup Options” steps, with a Shut Down button"></p>

### In Startup Options

You do this part once. Apple lets a new system start only after the Mac's owner has allowed it there. Do it right away, because the Mac doesn't start macOS by itself until it's finished. Some pictures here are drawings, so your screen may look a little different. Keep this page open on your phone.

**6. Hold the power button.** Press it once and keep holding, without letting go, until “Loading startup options” appears.

<p align="center"><img src="docs/images/install/5-hold-power.png" width="480" alt="Drawing: the power button at the top right of the keyboard; press and hold it"></p>

**7. Choose Inquiline Native,** then **Continue**. If you're asked to sign in, choose your Mac account and enter its password.

<p align="center"><img src="docs/images/install/6-startup-options.png" width="480" alt="Drawing: Macintosh HD, Inquiline Native and Options, with Inquiline Native chosen"></p>

**8. Allow Android to start.** Our window opens. Choose **Continue**.

<p align="center"><img src="docs/images/install/7-allow.png" width="480" alt="The window “Allow Android to start”, with a Continue button"></p>

**9. Enter your Mac password,** and choose **Install**.

<p align="center"><img src="docs/images/install/8-password.png" width="480" alt="A password field, with Cancel and Install buttons"></p>

**10. Restart.** At **Android is ready**, choose **Restart**. Android opens, and its first-time setup starts. That's it.

<p align="center"><img src="docs/images/install/9-ready.png" width="480" alt="The window “Android is ready”, with a Restart button"></p>

<p align="center"><img src="docs/images/android-on-mac.png" width="560" alt="Android 17's desktop running on a MacBook Air: wallpaper, a calendar widget, app folders and the taskbar"></p>

If you see “macOS needs to be reinstalled”, **don't reinstall anything**. Your macOS is fine, and only this part isn't finished yet. Hold the power button until the Mac is off, wait 10 seconds, and go on with step 6.

## Use

- **To open Android,** choose **Restart to Android…** in the app. This is for one start only: the one after that opens macOS again. Or hold the power button while the Mac starts, and choose **Inquiline Native** (**InquilineOS** if you first installed version 0.1 or 0.2).

  <p align="center"><img src="docs/images/install/10-restart.png" width="480" alt="The app shows “Android 17”, with a Restart to Android button"></p>
- **To go back to macOS,** open **Inquiline Native** in Android and choose **Restart to macOS…**. Or shut Android down and press the power button.
- **To update,** open the app. New versions of the app carry new Mac drivers for Android, and **Update…** writes them. Your Android apps and data stay.
- **If something doesn't work,** choose **Report a Problem…** in the app, on macOS or in Android. If Android crashes or doesn't start, use the one on macOS.
- **To remove it,** choose **Remove…** in the app. Android and all its data are deleted, and the space goes back to macOS. Never remove it any other way: see [Remove Android](#remove-android).

### Remove Android

> [!CAUTION]
> **Remove Android only with Remove… in the app.** Don't use Disk Utility or Terminal for it: Android has several parts on the Mac's internal disk, right next to macOS. Erasing the wrong one, or the whole disk, **deletes macOS and all your files**.
>
> If you already deleted the app, don't touch the disk. Download the app again, open it, and choose **Remove…**.

## What works

| | |
|---|---|
| Display, brightness, notch area | Works |
| Graphics | Works on the Mac's GPU, with Vulkan and OpenGL ES |
| Keyboard, its backlight, trackpad | Works |
| Wi-Fi, Bluetooth | Works |
| Bluetooth headphones | Work, with better codecs where the headphones have them |
| Speakers, headphone jack, microphone | Works. The speakers stay silent on [some desktop Macs](#macs) |
| Wired network | Works |
| Battery level, charge limit | Works on MacBooks |
| Automatic brightness | Works |
| Touch ID | Can't work: Apple keeps it for macOS |
| Video | Played by the Mac's video hardware (H.264, HEVC, VP9) |
| Screen recording | Uses the Mac's own encoder |
| Camera | Works |
| External displays | Work, with sound, one at a time |

Found a problem? Please [open an issue](https://github.com/inquiline-app/inquiline-native/issues).

## Macs

The Macs people have confirmed are under [Works on](#works-on). The others:

| | |
|---|---|
| Simulated only | The other Macs with M1 to M6. Every installation step passes with their hardware description, but we haven't heard from one that runs it yet |
| Can't be installed yet | MacBook Pro 14″ (M6), iMac (M6) |
| Speakers stay silent for now | iMac (M1, M3, M4), Mac mini (M4 Pro, M5 Pro), Mac Pro (M2 Ultra). Headphones and connected screens work |

## Privacy

Inquiline Native has no account and sends nothing about you on its own. The app connects to Google and Apple for the downloads, and to GitHub once a day to look for a new version. What Android itself sends to Google is up to Google and your settings in Android.

**Report a Problem…** makes a report only when you ask, and sends it only when you press **Send**. It has the messages of Android, its drivers and the installer, how busy the graphics were, and your Mac's model and disk layout. The app takes out email addresses, names of networks and accounts, network addresses, places and serial numbers, and you can read the report before you send it. It goes to our server at Cloudflare, only the developer can read it, and it is deleted after 30 days. Until then these messages stay on your Mac, in a small unused part of Android's space where new ones replace the oldest. They aren't encrypted there.

## How it works

- Google's Android image is written as it is, except for one partition, `vendor`, which holds the hardware drivers. The app rebuilds it on your Mac from Google's original and our drivers.
- Android and some apps may call the computer a Dell XPS Googlebook. That's the laptop Google made this image for, and we leave its identity as it is.
- The Mac starts Android through Aura and U-Boot, on the kernel of [Aurora Silicon](https://github.com/aurora-silicon) with a few additions.
- Graphics are Aurora Silicon's drivers for [Mesa](https://mesa3d.org).
- Installing and removing is done by Aurora Silicon's installer, behind our own window.
- macOS stays the default system. Apple's own security settings for macOS aren't changed; the lower setting applies to Android's startup volume only.

**No file of Google's or Apple's is in this app or repository.** Your Mac downloads them from Google and Apple, and Wi-Fi, Bluetooth and trackpad firmware come from Apple's files for your own Mac.

## Source code

| Folder | What it is |
|---|---|
| [`app`](app) | The Mac app |
| [`installer`](installer) | The install engine, and the scripts that rebuild `vendor` |
| [`kernel`](kernel) | Our changes to Aurora Silicon's kernel, and its configuration |
| [`boot`](boot) | How the startup file is put together, and Android's first program |
| [`android`](android) | Drivers and services for Android: audio, Bluetooth, camera, sensors, charging, graphics. And our app in Android |

The build scripts are the ones we use, and they expect our folder layout. The complete source of the GPL parts is attached to every release as `sources`; see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

## Thanks

This stands on the work of [Aurora Silicon](https://github.com/aurora-silicon), whose kernel, startup loader, graphics driver and installer we use, of [Asahi Linux](https://asahilinux.org), whose people brought Linux to Apple silicon, and of [gbos-vm](https://github.com/skylartaylor/gbos-vm) by Skylar Taylor-Barrick, which first ran this Android on a Mac in a virtual machine. None of them is affiliated with this project; please don't report its problems to them.

## Support Inquiline Native

Inquiline Native is free, and I make it in my spare time. If it's useful to you, you can [sponsor its development](https://github.com/sponsors/mehmedian).

### Sponsors

Thank you to everyone who supports Inquiline Native. Sponsors' names will be listed here.

## License

Our own code is under the [Apache License 2.0](LICENSE), except changes to other projects, which keep those projects' licenses. See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

There is no warranty, as the licenses say. Android is a trademark of Google LLC. Mac, MacBook Air, macOS and Touch ID are trademarks of Apple Inc. Inquiline Native isn't affiliated with or endorsed by Google or Apple.
