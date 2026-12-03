# MirrorDesk 1.3.1

Bilingual (English / Persian) Android screen mirroring and control for
**Windows and Linux**, built on scrcpy 5.0.1.

---

## English

### What's fixed in 1.3.1

- **Linux: window drag and edge resize now work correctly under GNOME.**
  - Pressing the title bar no longer makes the window jump so its corner
    lands under the pointer; the window now follows the mouse 1:1 from where
    you grabbed it.
  - All four window edges and corners resize the window; the cursor changes
    shape over each edge.
  - Maximize/restore and double-click maximize keep working as before.
- The title bar drag is unchanged on Windows and Wayland (the desktop still
  moves the window there).

### Downloads

| Asset | SHA-256 |
| --- | --- |
| `mirrordesk_1.3.1_amd64.deb` | `b093f2b8bd80c4f69a89529c5f0186059dc12e5aab68d38f11421232f8e67fd0` |

Windows assets are unchanged from 1.3.0.

### Requirements

- **Linux:** Debian/Ubuntu 64-bit, glibc 2.30+ (Ubuntu 20.04, 22.04, 24.04,
  Debian 11+), X11 session for the embedded view (Wayland shows a separate
  phone window)
- **Windows:** unchanged from 1.2.0 (Windows 10/11 64-bit)
- Android 5.0+ with USB debugging (audio: Android 11+)
- Xiaomi/HyperOS: enable "Install via USB" so the companion can install

---

## فارسی

### تغییرات نسخهٔ ۱.۳.۱

- **در لینوکس، جابه‌جایی و تغییر اندازهٔ پنجره اصلاح شد.**
  - با گرفتن نوار عنوان، پنجره دیگر نمی‌پرد و گوشه‌اش زیر نشانگر نمی‌آید؛
    پنجره دقیقاً از همان نقطه‌ای که گرفته‌اید با ماوس حرکت می‌کند.
  - هر چهار لبه و گوشهٔ پنجره اندازه را تغییر می‌دهند و شکل نشانگر روی هر لبه
    عوض می‌شود.
  - بیشینه‌سازی، بازگردانی و دوبار کلیک روی نوار عنوان مثل قبل کار می‌کنند.
- جابه‌جایی پنجره در ویندوز و وِیلند تغییری نکرده است.

| فایل | SHA-256 |
| --- | --- |
| `mirrordesk_1.3.1_amd64.deb` | `b093f2b8bd80c4f69a89529c5f0186059dc12e5aab68d38f11421232f8e67fd0` |

---

# MirrorDesk 1.3.0

Bilingual (English / Persian) Android screen mirroring and control for
**Windows and Linux**, built on scrcpy 5.0.1.

---

## English

### What's new in 1.3.0

- **Linux support.** MirrorDesk now runs on Debian/Ubuntu 64-bit desktops
  (X11). The deb bundles everything — the statically linked scrcpy client,
  adb, the Android server and the companion APK — and installs to
  `/opt/mirrordesk` with an applications-menu entry.
  - The embedded phone screen works like on Windows (the scrcpy window is
    placed inside the app), including mouse control and the sidebar buttons.
  - Compatible with **Ubuntu 20.04 and newer** and Debian 11+ (the package
    requires glibc 2.30 or newer; the scrcpy client itself is built to run
    with glibc as old as 2.17).
  - Under a **Wayland** session, embedding is not possible by design; the
    phone keeps its own normal window and MirrorDesk says so instead of
    waiting.
- **More robust companion installation.** The install now runs in the
  background, so the window never freezes for up to two minutes while the
  companion APK is copied to the phone (previously the whole app could hang
  and even ignore the close button until it finished).
- **Windows portable refresh.** The zip now bundles the Qt platform plugins
  and the ICU runtime explicitly, so it runs without relying on copies of
  those libraries being installed on the machine.

### Downloads

| Asset | SHA-256 |
| --- | --- |
| `mirrordesk_1.3.0_amd64.deb` | `014e07a9fa09cd50666dab8da4f6d054d9d4b21190422fd517f0e2e3cba6ebe3` |
| `MirrorDesk-1.3.0.zip` (Windows portable) | `472dc569e4553190a6a82e3681d5f2d84b471a40f35c14680534d537fcb0cd64` |
| `MirrorDesk-Setup-x64.exe` (Windows installer) | unchanged from 1.2.0 |

### Requirements

- **Linux:** Debian/Ubuntu 64-bit, glibc 2.30+ (Ubuntu 20.04, 22.04, 24.04,
  Debian 11+), X11 session for the embedded view (Wayland shows a separate
  phone window)
- **Windows:** unchanged from 1.2.0 (Windows 10/11 64-bit)
- Android 5.0+ with USB debugging (audio: Android 11+)
- Xiaomi/HyperOS: enable "Install via USB" so the companion can install

---

# MirrorDesk 1.2.0 (previous release)

Bilingual (English / Persian) Android screen mirroring and control for Windows,
built on scrcpy 5.0.1.

---

## English

### What's new in 1.2.0

- **Keyboard input now works in the embedded phone window.** Click the phone
  surface and type; text, digits, special keys and the Windows keyboard layout
  are delivered to the device. Persian and other Unicode text is typed through
  the bundled companion IME.
- **Mouse wheel behaves like a desktop app.**
  - Plain wheel scrolls lists, chats, contacts, settings and any other
    scrollable view.
  - **Ctrl + wheel** sends a pinch-to-zoom gesture in games (Clash of Clans,
    etc.), galleries and maps.
- **Clipboard sync for text, images and files.** Copy in Windows Explorer or
  take a screenshot, then press `Ctrl+V` over the phone surface.
- **Companion IME 1.3** for Unicode typing and clipboard/file transfer; the
  original phone keyboard is restored on exit.
- Embedded display, auto-rotation, device navigation keys, file manager, audio
  forwarding (Android 11+), persistent settings and a fully bilingual RTL/LTR
  interface.

### Downloads

| Asset | SHA-256 |
| --- | --- |
| `MirrorDesk-Setup-x64.exe` | `021A505F4AFC30331C3D4BC0BAA1BE6FB70A047E1AFBA488B729441B4EA8704E` |
| `MirrorDesk-1.2.0.zip` | `5960914612028E49B8DE96158744399C208F1BB37893DD128068E780F0A87D8D` |

- **Installer** — run `MirrorDesk-Setup-x64.exe`.
- **Portable** — extract `MirrorDesk-1.2.0.zip` and run `MirrorDesk.exe`. Keep
  all files together in the same folder.

### Requirements

- Windows 10/11 x64
- Android 5.0+ with USB debugging enabled (audio: Android 11+)
- USB data cable or wireless ADB

---

## فارسی

### تغییرات نسخهٔ ۱.۲.۰

- **ورودی صفحه‌کلید در پنجرهٔ داخلی گوشی اصلاح شد.** روی تصویر گوشی کلیک
  کنید و تایپ کنید؛ متن، اعداد، کلیدهای ویژه و چیدمان صفحه‌کلید ویندوز به گوشی
  منتقل می‌شوند. تایپ فارسی و یونیکد با صفحه‌کلید همراه انجام می‌شود.
- **چرخ ماوس مثل یک برنامهٔ دسکتاپ عمل می‌کند.**
  - چرخ معمولی لیست پیام‌ها، چت‌ها، مخاطبین، تنظیمات و هر بخش قابل‌اسکرول را
    اسکرول می‌کند.
  - **Ctrl + چرخ** ژست پینچ‌زوم را در بازی‌ها (مثل کلش اف کلنز)، گالری و نقشه
    می‌فرستد.
- **همگام‌سازی کلیپ‌بورد برای متن، عکس و فایل.** در ویندوز اکسپلورر کپی کنید
  یا اسکرین‌شات بگیرید و روی تصویر گوشی `Ctrl+V` بزنید.
- **صفحه‌کلید همراه نسخهٔ ۱.۳** برای تایپ یونیکد و انتقال کلیپ‌بورد/فایل؛
  صفحه‌کلید اصلی گوشی هنگام خروج بازگردانده می‌شود.
- نمایش داخلی، چرخش خودکار، کلیدهای ناوبری گوشی، مدیریت فایل، پخش صدا
  (اندروید ۱۱+)، تنظیمات ماندگار و رابط کاملاً دو زبانه با چیدمان راست‌به‌چپ و
  چپ‌به‌راست.

### دانلود

| فایل | SHA-256 |
| --- | --- |
| `MirrorDesk-Setup-x64.exe` | `021A505F4AFC30331C3D4BC0BAA1BE6FB70A047E1AFBA488B729441B4EA8704E` |
| `MirrorDesk-1.2.0.zip` | `5960914612028E49B8DE96158744399C208F1BB37893DD128068E780F0A87D8D` |

- **نسخهٔ نصبی** — `MirrorDesk-Setup-x64.exe` را اجرا کنید.
- **نسخهٔ پرتابل** — `MirrorDesk-1.2.0.zip` را استخراج کنید و
  `MirrorDesk.exe` را اجرا کنید. همهٔ فایل‌ها را کنار هم در یک پوشه نگه دارید.

### پیش‌نیازها

- ویندوز ۱۰/۱۱ ۶۴ بیتی
- اندروید ۵.۰ به بالا با «اشکال‌زدایی USB» فعال (برای صدا: اندروید ۱۱+)
- کابل USB مناسب انتقال داده یا اتصال بی‌سیم ADB
