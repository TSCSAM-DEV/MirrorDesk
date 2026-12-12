# MirrorDesk 1.3.3

Bilingual (English / Persian) Android screen mirroring and control for
**Windows and Linux**, built on scrcpy 5.0.1.

---

## English

### What's fixed in 1.3.3

- **Direct Persian typing now really lands in the editor.** The previous build
  sent the characters and the phone answered "success" for every one of them
  while the note stayed empty: the editor (MIUI notes uses a WebView) kept the
  input connection of the keyboard that was selected before, and the text was
  committed into that stale connection.
  - The companion keyboard (now version 1.4) reads the text back from the
    editor after committing it, and only reports success when the characters
    are really there.
  - When they are not, it asks the editor to rebuild its input connection and
    retries, instead of losing the text.
  - No clipboard is involved: you type and the characters appear.
- The companion APK is built by a script that uses the SDK actually installed
  and fails loudly, instead of silently reusing an old APK.

Verified with the installed deb and companion 1.4 on a Redmi Note 7
(Android 10): five Persian characters typed on the PC keyboard appeared in the
phone's note editor directly.

### Downloads

| Asset | SHA-256 |
| --- | --- |
| `mirrordesk_1.3.3_amd64.deb` | `4945ba5635f5062089c88a2b4daaa8573b8b4e6d4d757728b7e993412b535bdc` |

Windows assets are unchanged from 1.3.0 (the fix is in the Android companion
and the Linux GUI).

### Requirements

- **Linux:** Debian/Ubuntu 64-bit, glibc 2.30+ (Ubuntu 20.04, 22.04, 24.04,
  Debian 11+), X11 session for the embedded view (Wayland shows a separate
  phone window)
- **Windows:** unchanged from 1.2.0 (Windows 10/11 64-bit)
- Android 5.0+ with USB debugging (audio: Android 11+)
- Xiaomi/HyperOS: enable "Install via USB" so the companion can install

---

## فارسی

### تغییرات نسخهٔ ۱.۳.۳

- **تایپ مستقیم فارسی حالا واقعاً در ویرایشگر می‌نشیند.** نسخهٔ قبل کاراکترها
  را می‌فرستاد و گوشی برای همهٔ آن‌ها «موفق» پاسخ می‌داد، ولی یادداشت خالی
  می‌ماند؛ ویرایشگر یادداشت اتصال صفحه‌کلید قبلی را نگه می‌داشت و متن در
  همان اتصال کهنه ثبت می‌شد.
  - صفحه‌کلید همراه نسخهٔ ۱.۴ بعد از فرستادن متن، آن را از ویرایشگر پس
    می‌خواند و فقط وقتی موفقیت گزارش می‌کند که کاراکترها واقعاً نوشته شده
    باشند.
  - اگر نوشته نشده باشند، از ویرایشگر می‌خواهد اتصال ورودی را دوباره بسازد و
    دوباره تلاش می‌کند.
  - هیچ کپی‌پیستی در کار نیست؛ تایپ می‌کنید و متن می‌آید.
- بستهٔ صفحه‌کلید همراه با اسکریپتی ساخته می‌شود که از اس‌دی‌کی نصب‌شده
  استفاده می‌کند و در صورت خطا صریح شکست می‌خورد.

آزمایش واقعی روی ردمی نوت ۷ با اندروید ۱۰: پنج کاراکتر فارسی که روی
صفحه‌کلید کامپیوتر تایپ شد، مستقیم در ویرایشگر یادداشت گوشی ظاهر شد.

| فایل | SHA-256 |
| --- | --- |
| `mirrordesk_1.3.3_amd64.deb` | `4945ba5635f5062089c88a2b4daaa8573b8b4e6d4d757728b7e993412b535bdc` |

بسته‌های ویندوز نسبت به نسخهٔ ۱.۳.۰ تغییری نکرده‌اند.

---

# MirrorDesk 1.3.2

Bilingual (English / Persian) Android screen mirroring and control for
**Windows and Linux**, built on scrcpy 5.0.1.

---

## English

### What's fixed in 1.3.2

- **Typing Persian (and any non-Latin script) on Linux now reaches the phone.**
  The desktop input method (IBus/Fcitx) used to claim those key presses before
  the app saw them, so nothing was sent and the phone stayed empty. The client
  is now started with the desktop input method removed from its environment
  (`XMODIFIERS`, `SDL_IM_MODULE`, `GTK_IM_MODULE`, `QT_IM_MODULE` and
  `DBUS_SESSION_BUS_ADDRESS`), which is exactly how the Windows build has
  always worked.
- **The app selects the bundled companion keyboard itself, as soon as it
  connects to the phone** — before any editor on the phone has focus. When the
  switch happened later (on the first Persian character), the new keyboard had
  no working connection to the already-focused editor: the phone reported the
  text as committed while the note stayed empty.
- **The keyboard mode can no longer be switched away from Unicode typing.**
  The stored value is normalised to SDK mode once, and a `--keyboard` argument
  passed after `--` is ignored instead of silently disabling Persian.

Verified on a Xiaomi Redmi Note 7 (Android 10): with the installed
`mirrordesk_1.3.2_amd64.deb`, typing on the PC keyboard inserted «شسیبل» and
then «سلام دنیا» into the phone's Notes app (13 characters in the note), and
the phone's own keyboard was restored when the app closed.

### Downloads

| Asset | SHA-256 |
| --- | --- |
| `mirrordesk_1.3.2_amd64.deb` (56095464 bytes) | `50436310ae8f51d112f9dbc58aefc360921fff234bc6e2088a3d6ccafa141d61` |

Windows assets are unchanged from 1.3.0: the fix is Linux-only
(`scrcpy_environment()` returns `None` on Windows, so the Windows code path is
identical).

### Requirements

- **Linux:** Debian/Ubuntu 64-bit, glibc 2.30+ (Ubuntu 20.04, 22.04, 24.04,
  Debian 11+), X11 session for the embedded view (Wayland shows a separate
  phone window)
- **Windows:** unchanged from 1.2.0 (Windows 10/11 64-bit)
- Android 5.0+ with USB debugging (audio: Android 11+)
- Xiaomi/HyperOS: enable "Install via USB" so the companion can install

---

## فارسی

### تغییرات نسخهٔ ۱.۳.۲

- **تایپ فارسی در لینوکس حالا به گوشی می‌رسد.**
  روش ورودی دسکتاپ، مانند IBus، کلیدهای فارسی را قبل از رسیدن به برنامه
  می‌گرفت و چیزی به گوشی فرستاده نمی‌شد. حالا برنامهٔ کلاینت بدون روش ورودی
  دسکتاپ اجرا می‌شود؛ همان کاری که نسخهٔ ویندوز همیشه می‌کرد.
- **برنامه خودش صفحه‌کلید همراه را به‌محض اتصال به گوشی فعال می‌کند،**
  پیش از آنکه ویرایشگری در گوشی تمرکز بگیرد. اگر این تغییر بعداً انجام می‌شد،
  صفحه‌کلید تازه هیچ ارتباط کاری با ویرایشگرِ در حال تمرکز نداشت و متن در
  جای خالی ثبت می‌شد.
- **حالت صفحه‌کلید دیگر از تایپ یونیکد خارج نمی‌شود.** مقدار ذخیره‌شده یک بار
  به حالت SDK برگردانده می‌شود و آرگومان `--keyboard` بعد از `--` نادیده
  گرفته می‌شود.

آزمایش واقعی روی ردمی نوت ۷ با اندروید ۱۰: با نصب همین بسته، تایپ روی
صفحه‌کلید کامپیوتر عبارت‌های «شسیبل» و «سلام دنیا» را در برنامهٔ یادداشت گوشی
نوشت و صفحه‌کلید اصلی گوشی هنگام خروج بازگردانده شد.

| فایل | SHA-256 |
| --- | --- |
| `mirrordesk_1.3.2_amd64.deb` | `50436310ae8f51d112f9dbc58aefc360921fff234bc6e2088a3d6ccafa141d61` |

بسته‌های ویندوز نسبت به نسخهٔ ۱.۳.۰ تغییری نکرده‌اند؛ این اصلاح فقط مخصوص
لینوکس است.

---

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
| `mirrordesk_1.3.1_amd64.deb` | `797f117be2d7b2cf5d6425bc95125e7a07273f8737f5bcc892f9b8bc3edecb65` |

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
| `mirrordesk_1.3.1_amd64.deb` | `797f117be2d7b2cf5d6425bc95125e7a07273f8737f5bcc892f9b8bc3edecb65` |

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
