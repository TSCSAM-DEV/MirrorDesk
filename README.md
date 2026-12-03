<div align="center">

# MirrorDesk

**Bilingual (English / Persian) Android screen mirroring and control for Windows and Linux**

Built on [scrcpy](https://github.com/Genymobile/scrcpy) 5.0.1 · Version 1.3.1 · Apache-2.0

[English](README.md) · [فارسی](README.fa.md)

<img src="docs/screenshots/mirrordesk-en.png" width="360" alt="MirrorDesk waiting for a phone">

</div>

MirrorDesk turns scrcpy into a friendly desktop app for Windows and Linux. The
phone screen is embedded directly inside the app window — no separate mirror
window — with a slim sidebar for navigation, settings, files and logs. The
interface is fully bilingual (English and Persian, including RTL layout).

## Download

Get the latest build from the [Releases](../../releases/latest) page:

| Asset | Description |
| --- | --- |
| `MirrorDesk-Setup-x64.exe` | Windows installer (Start Menu + optional desktop shortcut) |
| `MirrorDesk-1.3.0.zip` | Windows portable — extract and run `MirrorDesk.exe` |
| `mirrordesk_1.3.1_amd64.deb` | Linux (Debian/Ubuntu, 64-bit x86) — `sudo apt install ./mirrordesk_1.3.1_amd64.deb` |

All packages are self-contained: adb, the scrcpy client, the Android server and
the companion APK are bundled. The Windows portable build needs no installation;
keep the files together in one folder.

## Features

- **Embedded phone screen** — the device display lives inside the MirrorDesk
  window, resizes with it and follows device rotation automatically.
- **Full keyboard control** — click the phone surface, then type. Text input,
  special keys and the Windows keyboard layout are forwarded to the device.
  Persian/Unicode typing works through the bundled companion IME.
- **Mouse that behaves like a desktop** — the wheel scrolls lists, chats,
  contacts and settings; **Ctrl + wheel** sends a pinch-to-zoom gesture for
  games (Clash of Clans, etc.), galleries and maps.
- **Clipboard sync** — `Ctrl+C`, `Ctrl+V` and `Ctrl+X` for text; paste images,
  videos and files copied in Windows Explorer or captured with a screenshot.
  Large transfers show their progress in the log.
- **Device sidebar** — power, Back, Home, Recents, volume keys, screen off and
  auto-rotate.
- **File manager** — browse the phone, download files and upload files.
- **Audio forwarding** — hear the phone on the PC (Android 11+).
- **Settings that persist** — language, device, bitrate, resolution, keyboard
  mode, audio, clipboard, stay-awake, auto-connect, wheel zoom and more.
- **Bilingual UI** — English and Persian, with correct right-to-left layout.
- **No root, nothing permanent** — scrcpy's server runs temporarily on the
  phone; the companion app can be removed at any time.

## Requirements

- **Windows 10 or 11 (64-bit)**, or **Linux (Debian/Ubuntu 64-bit; Ubuntu
  20.04 and newer, Debian 11 and newer)** with an X11 desktop
- **Android 5.0+** phone or tablet with USB debugging enabled
  (audio forwarding requires Android 11+)
- A USB data cable (wireless ADB is also supported)
- On Xiaomi/HyperOS devices, also enable **USB debugging (Security settings)**
  and allow **Install via USB** if the phone does not respond to taps or the
  companion app cannot be installed.

## Quick start

1. **Windows:** install `MirrorDesk-Setup-x64.exe` or extract the portable zip
   and run `MirrorDesk.exe`. **Linux:** install the deb
   (`sudo apt install ./mirrordesk_1.3.1_amd64.deb`) and start MirrorDesk from
   the applications menu, or run `mirrordesk`.
2. On the phone, enable **Developer options** (tap *Settings → About phone →
   Build number* seven times) and turn on **USB debugging**.
3. Connect the phone with a USB cable and accept the *Allow USB debugging*
   prompt.
4. MirrorDesk detects the device and connects automatically. The phone screen
   appears inside the window.

If automatic connection is disabled, pick the device in **Settings → Device**
and press **Connect**, or start the app with:

```bat
MirrorDesk.exe --connect
```

> **Wayland note:** embedding another application's window is an X11
> capability. Under a Wayland session MirrorDesk still mirrors and controls
> the phone, but the phone keeps its own separate window instead of living
> inside the app.

### Typing

Click anywhere on the phone surface first; this gives the embedded screen
keyboard focus. Then type normally. The companion app is installed
automatically the first time and is used for Unicode (including Persian) text;
the original phone keyboard is restored when MirrorDesk exits.

### Scrolling and zooming

- **Wheel** — scrolls lists, chats, contacts, settings and any other scrollable
  view on the phone.
- **Ctrl + wheel up/down** — pinch zoom in games, galleries, maps and other
  zoomable screens.

The behavior is enabled by *“Ctrl + mouse wheel zooms; plain wheel scrolls”* in
Settings (on by default).

## Project layout

| Path | Contents |
| --- | --- |
| `gui/` | MirrorDesk desktop GUI (Python / PySide6) |
| `helper/` | Companion Android IME for Unicode text and clipboard transfer |
| `server/` | scrcpy Android server |
| `app/` | scrcpy desktop client (C / SDL3) |
| `scripts/` | Windows build, packaging and installer scripts |
| `doc/` | Upstream scrcpy documentation |

## Building from source

MirrorDesk uses the upstream scrcpy build for the native client and adds its own
Android server/helper and Python GUI.

**Windows prerequisites**

- Windows 10/11 x64
- [MSYS2](https://www.msys2.org/) UCRT64 with `meson`, `ninja`, SDL3 and the
  other scrcpy dependencies (see [scrcpy build docs](doc/build.md))
- Android SDK (build-tools + platform-tools) and JDK 17 (Android Studio's JBR
  works)
- Python 3.11+ with `PySide6` and `PyInstaller`
- [Inno Setup 7](https://jrsoftware.org/isinfo.php) for the installer

**Windows build steps**

```powershell
# 1. Native scrcpy client (meson/ninja in MSYS2)
meson setup build-client
ninja -C build-client

# 2. Android server and companion APK
powershell -File scripts\build_server.ps1
powershell -File scripts\build_helper.ps1

# 3. Python GUI (creates gui\.venv if needed)
powershell -File scripts\build_gui.ps1

# 4. Portable package + zip + installer
powershell -File scripts\build_package.ps1 -Zip
powershell -File scripts\build_installer.ps1
```

`scripts\build_all.ps1` runs the server, helper, GUI, package and installer
steps in order. Set `ANDROID_HOME` to your Android SDK if it is not in the
default location.

**Linux prerequisites** (x86-64)

- build tools: `meson ninja-build cmake nasm pkg-config libtool automake autoconf`
- SDL/VA-API headers: `libdrm-dev libva-dev libusb-1.0-0-dev` plus the X11/
  Wayland development packages SDL wants (`libx11-dev libxext-dev libxrandr-dev
  libxrender-dev libxfixes-dev libxcursor-dev libxi-dev libxss-dev libxtst-dev
  libasound2-dev libv4l-dev libwayland-dev`)
- Python 3.8+ with `PySide6` and `PyInstaller` (the bundle's glibc floor is
  the floor of the distribution you build on — build on the oldest release
  you want to support)
- the Windows client can be cross-built from Linux with
  `gcc-mingw-w64-x86-64`, `libz-mingw-w64-dev` and `mingw-w64-tools`

**Linux build steps**

```bash
# 1. Native scrcpy client (statically linked; floor GLIBC 2.17)
bash release/build_linux.sh x86_64

# 2. Android server + companion APK (optional: existing artifacts under
#    out/server-build and out/helper-build are reused when no SDK is present)
bash scripts/build_server_helper.sh

# 3. GUI bundle (build on Ubuntu 20.04 for a GLIBC 2.30 floor; building on a
#    newer release raises the floor to that release's glibc)
bash scripts/build_gui_linux.sh

# 4. Assemble the portable package and build the deb
bash scripts/build_linux_package.sh
VERSION=1.3.1 bash scripts/build_deb.sh
```

The deb is written to `out/deb/mirrordesk_<version>_amd64.deb`.

## License and credits

MirrorDesk is released under the **Apache License 2.0** (see [LICENSE](LICENSE)).

It is based on [scrcpy](https://github.com/Genymobile/scrcpy) by Genymobile and
contributors, also licensed under Apache-2.0. The upstream README is kept in
[README-scrcpy.md](README-scrcpy.md). scrcpy is a separate project; please
report scrcpy-specific issues upstream.

MirrorDesk is an independent project and is not affiliated with Genymobile,
Google, Supercell or any device manufacturer.
