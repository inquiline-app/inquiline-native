<p align="center">
  <img src="docs/images/AppIcon.svg" width="128" alt="Inquiline Native's icon">
</p>

<h1 align="center">Inquiline Native</h1>

<p align="center"><b>Google's own desktop Android 17, native on Mac.</b><br>Installed next to macOS. Not a custom ROM, not a virtual machine.</p>

<p align="center">
  <img src="https://img.shields.io/badge/Mac-MacBook%20Air%2015%E2%80%B3%20M2%20%7C%2013%E2%80%B3%20M1-lightgrey" alt="MacBook Air: 15-inch with M2, 13-inch with M1">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue" alt="Apache 2.0 license"></a>
</p>

<p align="center"><a href="https://github.com/inquiline-app/inquiline-native/releases/latest"><b>Download</b></a> · <a href="#before-you-install">Before you install</a> · <a href="#install">How to install</a> · <a href="#what-works">What works</a> · <a href="https://github.com/sponsors/mehmedian">Sponsor</a></p>

<p align="center">
  <img src="docs/images/android-on-mac.png" width="52%" alt="Android 17's desktop on the 15-inch MacBook Air with M2: wallpaper, a calendar widget, app folders and the taskbar">
  <img src="docs/images/android-on-mac-m1.png" width="46%" alt="The same desktop on the 13-inch MacBook Air with M1">
  <br><sub>15-inch MacBook Air with M2, and 13-inch MacBook Air with M1</sub>
</p>

Inquiline Native puts Google's desktop Android on your Mac's disk, beside macOS. It starts on the Mac's own hardware, with no virtual machine in between.

**It's Android for laptops, not a stretched tablet.** Apps open in windows you can move and resize, with a taskbar, and it's made for a keyboard and trackpad.

**It isn't a custom ROM.** The app downloads Google's official Android 17 image from Google's servers and checks it. Google's system stays as it is; only the hardware drivers and the way it starts are ours, so that it runs on a Mac. Google doesn't make or support this Mac version.

One Mac app does it all: it makes room, installs Android, updates its drivers, restarts into it, and removes it again.

If you want Android apps in windows on your Mac desktop, that's [Inquiline](https://github.com/inquiline-app/inquiline).

## Before you install

Installing changes your Mac's disk. Please read this first.

- **Two Macs are supported:** the 15-inch MacBook Air with M2 (2023), and, as experimental, the 13-inch MacBook Air with M1 (2020). The app won't install on any other Mac.
- **On the M1, one USB-C port only charges.** While Android runs, use the port closest to the hinge for everything else.
- **Back up your Mac.** Installing makes macOS's part of the disk smaller. Your files stay, but have a backup before you change a disk.
- **You choose the size once.** Android gets at least 32 GB, and the size can't be changed later without installing again.
- **Android's screen lock is weaker than your Mac's.** It isn't backed by a security chip here. Android's data is encrypted, but don't rely on it for sensitive accounts.
- **The Mac may restart once more after you've used Android.** At its next start the Apple logo can appear twice. macOS then opens normally.
- **It isn't a certified Google device.** Some apps, such as banking and streaming apps, may refuse to run.

## Install

You need macOS 14 or later, an administrator's password, and an internet connection. About 8 GB is downloaded.

### On macOS

**1. Get the app.** Download the disk image from [Releases](https://github.com/inquiline-app/inquiline-native/releases), drag **Inquiline Native** onto the Applications folder, and open it.

**2. Choose Install.** Android is downloaded from Google, and this Mac's startup files from Apple.

<p align="center"><img src="docs/images/install/1-install.png" width="480" alt="The Inquiline Native window: “Android is not installed”, with an Install button"></p>

**3. Share the disk.** Drag the slider to choose how much space Android gets, choose **Install…**, and enter your Mac password. Keep the Mac on and plugged in.

<p align="center"><img src="docs/images/install/2-share-disk.png" width="480" alt="Both downloads are done; a slider shares the disk between macOS, 430 GB, and Android, 64 GB"></p>

**4. Shut down.** When the app shows **Finish in Startup Options**, choose **Shut Down…** and wait 10 seconds after the screen goes dark. A restart doesn't work for this step.

<p align="center"><img src="docs/images/install/3-shut-down.png" width="480" alt="The “Finish in Startup Options” steps, with a Shut Down button"></p>

### In Startup Options and Recovery

You do this part once. Apple lets a new system start only after the Mac's owner has allowed it there. The pictures in this part are drawings, so your screen looks a little different. Keep this page open on your phone.

**5. Hold the power button.** Press it once and keep holding, without letting go, until “Loading startup options” appears.

<p align="center"><img src="docs/images/install/4-hold-power.png" width="480" alt="Drawing: the power button at the top right of the keyboard; press and hold it"></p>

**6. Choose InquilineOS,** then **Continue**.

<p align="center"><img src="docs/images/install/5-startup-options.png" width="480" alt="Drawing: Macintosh HD, InquilineOS and Options, with InquilineOS chosen"></p>

**7. Sign in.** Choose your Mac account if you're asked, and enter its password.

<p align="center"><img src="docs/images/install/5b-sign-in.png" width="480" alt="Drawing: your Mac account with a password field"></p>

**8. Enter your password.** A Terminal window opens. Press Return, then type your Mac password and press Return. Nothing appears while you type a password; that's normal.

<p align="center"><img src="docs/images/install/6a-recovery-password.png" width="560" alt="Drawing: the Terminal window explains the security change, then asks for your password"></p>

**9. Confirm with y.** The window fills with a warning from Apple's own tool and a long list of settings. That's expected, and it's about Android's startup volume, not about your macOS. When it asks if you're sure, type **y** and press Return.

<p align="center"><img src="docs/images/install/6b-recovery-confirm.png" width="560" alt="Drawing: the question “Are you sure you want to do this?”, answered with y"></p>

**10. Enter your name and password once more.** For **Username**, type your account name exactly as step 8 showed it, after “Password for”. Then enter the same password.

<p align="center"><img src="docs/images/install/6c-recovery-account.png" width="560" alt="Drawing: the window asks for a username and a password"></p>

**11. Finish.** At “Installation complete!”, press Return. The Mac shuts down.

<p align="center"><img src="docs/images/install/6d-recovery-done.png" width="560" alt="Drawing: the window says “Installation complete!”"></p>

If the Mac starts by itself (this can happen with a monitor or a USB-C hub connected), or keeps restarting, nothing is broken and you don't have to install again: Android's startup volume isn't finished yet, so it can't start on its own. Hold the power button for 10 seconds until the Mac is off, then go on with step 5.

If the text window says that the Mac did not start in the right mode, press Return, let it shut down, and repeat steps 5 to 8. The button has to be held in one go.

### Start Android

**12. Turn the Mac on.** It starts macOS as before. Open the app and choose **Restart to Android…**.

<p align="center"><img src="docs/images/install/7-restart.png" width="480" alt="The app shows “Android 17”, with a Restart to Android button"></p>

Android's desktop comes up, and its first-time setup starts. That's it.

<p align="center"><img src="docs/images/android-on-mac.png" width="560" alt="Android 17's desktop running on a MacBook Air: wallpaper, a calendar widget, app folders and the taskbar"></p>

The downloads are deleted once Android is installed. Updates don't need them: what they use stays in Android's part of the disk.

## Use

- **To open Android,** once it is finished in Startup Options, choose **Restart to Android…** in the app. This is for one start only: the one after that opens macOS again. Or hold the power button while the Mac starts, and choose **InquilineOS**.
- **To go back to macOS,** shut Android down and press the power button.
- **To update,** open the app. New versions of the app carry new Mac drivers for Android, and **Update…** writes them. Your Android apps and data stay.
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
| Bluetooth headphones | Sound works; their microphone doesn't yet, so the Mac's own is used |
| Speakers, headphone jack, microphone | Works |
| Battery level, charge limit | Works |
| Automatic brightness | Works |
| Touch ID | Can't work: Apple keeps it for macOS |
| Video | Decoded by the processor, not by the video hardware |
| Camera | Works |
| Motion sensor | Doesn't work yet |
| External displays | Work over USB-C, one at a time, without sound. M2: either port. M1: the port closest to the hinge |

Found a problem? Please [open an issue](https://github.com/inquiline-app/inquiline-native/issues).

## Privacy

Inquiline Native collects nothing and has no account. The app connects to Google and Apple for the downloads, and to GitHub once a day to look for a new version. What Android itself sends to Google is up to Google and your settings in Android.

## How it works

- Google's Android image is written as it is, except for one partition, `vendor`, which holds the hardware drivers. The app rebuilds it on your Mac from Google's original and our drivers.
- Android and some apps may call the computer a Dell XPS Googlebook. That's the laptop Google made this image for, and we leave its identity as it is.
- The Mac starts Android through [m1n1](https://github.com/AsahiLinux/m1n1) and [U-Boot](https://github.com/AsahiLinux/u-boot), on the [Asahi Linux](https://asahilinux.org) kernel with a few additions.
- Graphics are [Mesa](https://mesa3d.org)'s Asahi and Honeykrisp drivers.
- macOS stays the default system. Apple's own security settings for macOS aren't changed; the lower setting applies to Android's startup volume only.

**No file of Google's or Apple's is in this app or repository.** Your Mac downloads them from Google and Apple, and Wi-Fi, Bluetooth and trackpad firmware come from Apple's files for your own Mac.

## Source code

| Folder | What it is |
|---|---|
| [`app`](app) | The Mac app |
| [`installer`](installer) | The install engine, and the scripts that rebuild `vendor` |
| [`kernel`](kernel) | Our changes to the Asahi kernel, and its configuration |
| [`boot`](boot) | Our changes to m1n1 and U-Boot, and Android's first program |
| [`android`](android) | Drivers and services for Android: audio, Bluetooth, camera, sensors, charging, graphics |

The build scripts are the ones we use, and they expect our folder layout. The complete source of the GPL parts is attached to every release as `sources`; see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

## Thanks

This stands on the work of [Asahi Linux](https://asahilinux.org), whose people brought Linux to Apple silicon, and of [gbos-vm](https://github.com/skylartaylor/gbos-vm) by Skylar Taylor-Barrick, which first ran this Android on a Mac in a virtual machine. Neither is affiliated with this project; please don't report its problems to them.

## Support Inquiline Native

Inquiline Native is free, and I make it in my spare time. If it's useful to you, you can [sponsor its development](https://github.com/sponsors/mehmedian).

### Sponsors

Thank you to everyone who supports Inquiline Native. Sponsors' names will be listed here.

## License

Our own code is under the [Apache License 2.0](LICENSE), except changes to other projects, which keep those projects' licenses. See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

There is no warranty, as the licenses say. Android is a trademark of Google LLC. Mac, MacBook Air, macOS and Touch ID are trademarks of Apple Inc. Inquiline Native isn't affiliated with or endorsed by Google or Apple.
