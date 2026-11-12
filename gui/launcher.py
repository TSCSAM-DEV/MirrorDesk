"""Scrcpy Manager — a small Persian/RTL desktop front-end for scrcpy on Windows."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "Scrcpy Manager"
APP_VERSION = "1.0.0"
SCRCPY_VERSION = "5.0.1"
HELPER_PACKAGE = "com.scrcpy.bridge"
HELPER_IME = "com.scrcpy.bridge/.ScrcpyImeService"
HELPER_VERSION = "1.1"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def app_dir() -> Path:
    """Directory containing scrcpy.exe and its supporting files."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1] / "out" / "dist"


def asset_path(name: str) -> Path | None:
    base = app_dir()
    candidates = [base / name, Path(__file__).resolve().parents[1] / "app" / "data" / name]
    for path in candidates:
        if path.exists():
            return path
    return None


def hidden_run(args: list[str], timeout: float = 15) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


@dataclass
class Device:
    serial: str
    state: str
    model: str

    @property
    def label(self) -> str:
        name = self.model.replace("_", " ").strip() or "دستگاه اندروید"
        return f"{name} — {self.serial}"

    @property
    def usable(self) -> bool:
        return self.state == "device"


class ScrcpyProcess(QObject):
    output = Signal(str)
    started = Signal()
    finished = Signal(int)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, program: Path, args: list[str], cwd: Path) -> None:
        try:
            self._proc = subprocess.Popen(
                [str(program), *args],
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            self.failed.emit(str(exc))
            return

        self.started.emit()
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()
        threading.Thread(target=self._wait, daemon=True).start()

    def _read_output(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        for line in proc.stdout:
            self.output.emit(line.rstrip("\r\n"))

    def _wait(self) -> None:
        proc = self._proc
        assert proc is not None
        code = proc.wait()
        if self._reader is not None:
            self._reader.join(timeout=1.0)
        self.finished.emit(code)

    def terminate(self) -> None:
        if not self.is_running():
            return
        try:
            self._proc.terminate()
        except OSError:
            return

        def force_kill() -> None:
            if self.is_running():
                try:
                    self._proc.kill()
                except OSError:
                    pass

        threading.Timer(3.0, force_kill).start()


class ManagerWindow(QMainWindow):
    log_line = Signal(str)
    helper_status = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.base = app_dir()
        self.settings = QSettings("ScrcpyManager", "ScrcpyManager")
        self.proc = ScrcpyProcess(self)
        self.proc.output.connect(self.append_output)
        self.proc.started.connect(self.on_process_started)
        self.proc.finished.connect(self.on_process_finished)
        self.proc.failed.connect(self.on_process_failed)
        self.log_line.connect(self.append_output)
        self.helper_status.connect(self.helper_label_set)

        self.devices: list[Device] = []
        self.original_ime: str | None = None
        self._user_stopped = False
        self._connected_once = False
        self._helper_checked_serial: str | None = None

        self.setWindowTitle(APP_NAME)
        icon = asset_path("scrcpy.png")
        if icon:
            self.setWindowIcon(QIcon(str(icon)))
        screen = QApplication.primaryScreen().availableGeometry()
        width = min(1080, max(900, screen.width() - 80))
        height = min(760, max(560, screen.height() - 70))
        self.resize(width, height)
        self.setMinimumSize(900, 560)

        self._build_ui()
        self._load_settings()

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(3000)
        self.refresh_timer.timeout.connect(self.refresh_devices)
        self.refresh_timer.start()
        QTimer.singleShot(250, self.refresh_devices)

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 20, 22, 16)
        outer.setSpacing(14)

        outer.addLayout(self._build_header())

        self.device_card = QFrame()
        self.device_card.setObjectName("Card")
        device_layout = QVBoxLayout(self.device_card)
        device_layout.setContentsMargins(18, 12, 18, 14)
        device_layout.setSpacing(6)

        device_label = QLabel("دستگاه متصل")
        device_label.setObjectName("Muted")
        device_layout.addWidget(device_label)

        device_row = QHBoxLayout()
        device_row.setSpacing(10)
        self.device_combo = QComboBox()
        self._configure_combo(self.device_combo)
        self.device_combo.setMinimumWidth(220)
        self.device_combo.currentIndexChanged.connect(self._update_device_state)
        self.refresh_button = QPushButton("بازخوانی")
        self.refresh_button.clicked.connect(self.refresh_devices)
        self.connect_button = QPushButton("اتصال")
        self.connect_button.setObjectName("Primary")
        self.connect_button.setMinimumWidth(130)
        self.connect_button.clicked.connect(self.toggle_connection)
        device_row.addWidget(self.device_combo, 1)
        device_row.addWidget(self.refresh_button)
        device_row.addWidget(self.connect_button)
        device_layout.addLayout(device_row)

        self.device_hint = QLabel("")
        self.device_hint.setObjectName("Hint")
        self.device_hint.setWordWrap(True)
        self.device_hint.hide()
        device_layout.addWidget(self.device_hint)
        outer.addWidget(self.device_card)

        content = QHBoxLayout()
        content.setSpacing(14)
        self.settings_card = self._build_settings_card()
        self.settings_card.setFixedWidth(392)
        content.addWidget(self.settings_card, 0)
        self.log_card = self._build_log_card()
        content.addWidget(self.log_card, 1)
        outer.addLayout(content, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.footer_status = QLabel("")
        self.footer_status.setObjectName("Muted")
        self.helper_label = QLabel("افزونه گوشی: بررسی نشده")
        self.helper_label.setObjectName("Muted")
        help_button = QPushButton("راهنما")
        help_button.setObjectName("Ghost")
        help_button.clicked.connect(self.show_help)
        about_button = QPushButton("درباره")
        about_button.setObjectName("Ghost")
        about_button.clicked.connect(self.show_about)
        footer.addWidget(self.footer_status, 1)
        footer.addWidget(self.helper_label)
        footer.addWidget(help_button)
        footer.addWidget(about_button)
        outer.addLayout(footer)

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(14)

        icon_label = QLabel()
        icon = asset_path("scrcpy.png")
        if icon:
            pixmap = QPixmap(str(icon)).scaled(
                44,
                44,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            icon_label.setPixmap(pixmap)
        header.addWidget(icon_label)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel(APP_NAME)
        title.setObjectName("Title")
        title.setAlignment(Qt.AlignmentFlag.AlignRight)
        subtitle = QLabel("نمایش و کنترل گوشی اندروید روی ویندوز")
        subtitle.setObjectName("Subtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignRight)
        subtitle.setWordWrap(True)
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)

        self.status_pill = QLabel("وصل نشده")
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._set_status("وصل نشده", "idle")
        header.addWidget(self.status_pill)
        return header

    def _build_settings_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        title = QLabel("تنظیمات اتصال")
        title.setObjectName("CardTitle")
        layout.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll.setMinimumHeight(160)
        scroll.viewport().setAutoFillBackground(False)

        inner = QWidget()
        inner.setObjectName("ScrollInner")
        inner.setAutoFillBackground(False)
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(0, 0, 0, 0)
        inner_layout.setSpacing(6)

        form = QFormLayout()
        form.setSpacing(8)
        form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )

        self.bitrate_combo = QComboBox()
        self._configure_combo(self.bitrate_combo)
        for text, value in (
            ("۲ Mbps", "2M"),
            ("۴ Mbps", "4M"),
            ("۸ Mbps (پیشنهادی)", "8M"),
            ("۱۶ Mbps", "16M"),
            ("۳۲ Mbps", "32M"),
        ):
            self.bitrate_combo.addItem(text, value)

        self.size_combo = QComboBox()
        self._configure_combo(self.size_combo)
        for text, value in (
            ("اندازهٔ اصلی", "0"),
            ("۱۹۲۰ پیکسل", "1920"),
            ("۱۲۸۰ پیکسل", "1280"),
            ("۱۰۲۴ پیکسل", "1024"),
            ("۷۲۰ پیکسل", "720"),
        ):
            self.size_combo.addItem(text, value)

        self.keyboard_combo = QComboBox()
        self._configure_combo(self.keyboard_combo)
        self.keyboard_combo.addItem("SDK — پشتیبانی فارسی", "sdk")
        self.keyboard_combo.addItem("UHID — صفحه‌کلید فیزیکی", "uhid")
        self.keyboard_combo.setToolTip(
            "برای تایپ فارسی حالت SDK لازم است. حالت UHID فقط برای صفحه‌کلید فیزیکی لاتین مناسب است."
        )

        form.addRow("کیفیت ویدیو", self.bitrate_combo)
        form.addRow("حداکثر ابعاد تصویر", self.size_combo)
        form.addRow("حالت صفحه‌کلید", self.keyboard_combo)
        inner_layout.addLayout(form)

        self.audio_check = QCheckBox("پخش صدای گوشی در ویندوز")
        self.clipboard_check = QCheckBox("همگام‌سازی کلیپ‌بورد (متن، عکس، فایل)")
        self.clipboard_check.setToolTip(
            "با فعال بودن این گزینه، Ctrl+V در پنجرهٔ اسکرین‌کپی محتوای کلیپ‌بورد ویندوز را به گوشی می‌فرستد."
        )
        self.fullscreen_check = QCheckBox("شروع در حالت تمام‌صفحه")
        self.top_check = QCheckBox("همیشه روی پنجره‌های دیگر")
        self.awake_check = QCheckBox("روشن نگه‌داشتن صفحهٔ گوشی")
        self.screen_off_check = QCheckBox("خاموش کردن صفحهٔ گوشی هنگام اتصال")
        self.autoupdate_check = QCheckBox("نصب یا به‌روزرسانی خودکار افزونهٔ گوشی")
        self.restore_ime_check = QCheckBox("بازیابی صفحه‌کلید اصلی پس از خروج")

        for check in (
            self.audio_check,
            self.clipboard_check,
            self.fullscreen_check,
            self.top_check,
            self.awake_check,
            self.screen_off_check,
            self.autoupdate_check,
            self.restore_ime_check,
        ):
            check.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            inner_layout.addWidget(check)

        inner_layout.addStretch()
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)

        helper_row = QHBoxLayout()
        self.helper_button = QPushButton("نصب افزونه")
        self.helper_button.setToolTip("نصب یا به‌روزرسانی افزونهٔ گوشی (لازم برای تایپ فارسی و انتقال فایل)")
        self.helper_button.clicked.connect(self.install_helper)
        self.restore_button = QPushButton("بازیابی صفحه‌کلید")
        self.restore_button.clicked.connect(self.restore_keyboard)
        helper_row.addWidget(self.helper_button)
        helper_row.addWidget(self.restore_button)
        layout.addLayout(helper_row)

        return card

    def _configure_combo(self, combo: QComboBox) -> None:
        combo.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        combo.view().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(10)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _build_log_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumWidth(320)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("گزارش اجرا")
        title.setObjectName("CardTitle")
        clear_button = QPushButton("پاک کردن")
        clear_button.setObjectName("Ghost")
        clear_button.clicked.connect(lambda: self.log_view.clear())
        header.addWidget(title)
        header.addStretch()
        header.addWidget(clear_button)
        layout.addLayout(header)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.log_view.setPlaceholderText("خروجی scrcpy اینجا نمایش داده می‌شود…")
        layout.addWidget(self.log_view, 1)
        return card

    # ------------------------------------------------------------- settings

    def _get_bool(self, key: str, default: bool) -> bool:
        value = self.settings.value(key, default)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes")

    def _load_settings(self) -> None:
        s = self.settings
        self._select_data(self.bitrate_combo, s.value("bitrate", "8M"))
        self._select_data(self.size_combo, s.value("max_size", "0"))
        self._select_data(self.keyboard_combo, s.value("keyboard", "sdk"))
        self.audio_check.setChecked(self._get_bool("audio", True))
        self.clipboard_check.setChecked(self._get_bool("clipboard", True))
        self.fullscreen_check.setChecked(self._get_bool("fullscreen", False))
        self.top_check.setChecked(self._get_bool("always_on_top", False))
        self.awake_check.setChecked(self._get_bool("stay_awake", False))
        self.screen_off_check.setChecked(self._get_bool("turn_screen_off", False))
        self.autoupdate_check.setChecked(self._get_bool("auto_update", True))
        self.restore_ime_check.setChecked(self._get_bool("restore_ime", True))

    def _save_settings(self) -> None:
        s = self.settings
        s.setValue("bitrate", self.bitrate_combo.currentData())
        s.setValue("max_size", self.size_combo.currentData())
        s.setValue("keyboard", self.keyboard_combo.currentData())
        s.setValue("audio", self.audio_check.isChecked())
        s.setValue("clipboard", self.clipboard_check.isChecked())
        s.setValue("fullscreen", self.fullscreen_check.isChecked())
        s.setValue("always_on_top", self.top_check.isChecked())
        s.setValue("stay_awake", self.awake_check.isChecked())
        s.setValue("turn_screen_off", self.screen_off_check.isChecked())
        s.setValue("auto_update", self.autoupdate_check.isChecked())
        s.setValue("restore_ime", self.restore_ime_check.isChecked())
        if self.current_device():
            s.setValue("last_serial", self.current_device().serial)

    @staticmethod
    def _select_data(combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    # --------------------------------------------------------------- devices

    def adb(self) -> str | None:
        local = self.base / "adb.exe"
        if local.exists():
            return str(local)
        return shutil.which("adb")

    def current_device(self) -> Device | None:
        data = self.device_combo.currentData()
        return data if isinstance(data, Device) else None

    def refresh_devices(self) -> None:
        if self.proc.is_running():
            return
        adb = self.adb()
        if not adb:
            self._set_status("adb پیدا نشد", "err")
            self.device_hint.setText("فایل adb.exe در کنار برنامه پیدا نشد.")
            self.device_hint.show()
            return

        selected = self.current_device().serial if self.current_device() else None
        if selected is None:
            selected = self.settings.value("last_serial", "", type=str)

        try:
            result = hidden_run([adb, "devices", "-l"], timeout=6)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._set_status("خطا در adb", "err")
            self.device_hint.setText(f"اجرای adb ناموفق بود: {exc}")
            self.device_hint.show()
            return

        devices = self._parse_devices(result.stdout)
        self.devices = devices

        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for device in devices:
            state_text = {
                "device": "آماده",
                "unauthorized": "تأییدنشده",
                "offline": "آفلاین",
                "connecting": "در حال اتصال",
            }.get(device.state, device.state)
            self.device_combo.addItem(f"{device.label}  ·  {state_text}", device)
        self.device_combo.blockSignals(False)

        if not devices:
            self.device_combo.addItem("هیچ دستگاهی یافت نشد", None)
            self._set_status("وصل نشده", "idle")
            self.device_hint.setText(
                "کابل USB را وصل کنید و در گوشی «اشکال‌زدایی USB» را فعال کنید."
            )
            self.device_hint.show()
            self.device_combo.setEnabled(False)
            self.connect_button.setEnabled(False)
            return

        self.device_combo.setEnabled(True)
        index = 0
        for i in range(self.device_combo.count()):
            data = self.device_combo.itemData(i)
            if isinstance(data, Device) and data.serial == selected:
                index = i
                break
        self.device_combo.setCurrentIndex(index)
        self._update_device_state()

    @staticmethod
    def _parse_devices(text: str) -> list[Device]:
        devices = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            model = ""
            for part in parts[2:]:
                if part.startswith("model:"):
                    model = part[len("model:"):]
                    break
            devices.append(Device(serial=serial, state=state, model=model))
        return devices

    def _update_device_state(self) -> None:
        device = self.current_device()
        if not device:
            self.connect_button.setEnabled(False)
            self.device_hint.hide()
            self._set_status("وصل نشده", "idle")
            return

        if device.usable:
            self.connect_button.setEnabled(True)
            self.device_hint.hide()
            self._set_status("آماده برای اتصال", "ok")
            self.footer_status.setText(f"دستگاه انتخاب‌شده: {device.label}")
            self._check_helper_async(device.serial)
        else:
            self.connect_button.setEnabled(False)
            if device.state == "unauthorized":
                self._set_status("دسترسی تأییدنشده", "warn")
                self.device_hint.setText(
                    "روی صفحهٔ گوشی پنجرهٔ «Allow USB debugging» را تأیید کنید. "
                    "اگر نمایش داده نشد، در تنظیمات برنامه‌ساز، گزینهٔ Revoke USB debugging authorizations را بزنید."
                )
            else:
                self._set_status("دستگاه آفلاین", "warn")
                self.device_hint.setText("وضعیت دستگاه آفلاین است؛ کابل را دوباره وصل کنید.")
            self.device_hint.show()

    def _check_helper_async(self, serial: str) -> None:
        adb = self.adb()
        if not adb or serial == self._helper_checked_serial:
            return
        self._helper_checked_serial = serial
        auto_update = self.autoupdate_check.isChecked()

        def worker() -> None:
            try:
                result = hidden_run(
                    [adb, "-s", serial, "shell", "pm", "path", HELPER_PACKAGE], timeout=8
                )
                installed = "package:" in (result.stdout or "")
                version = None
                if installed:
                    dump = hidden_run(
                        [adb, "-s", serial, "shell", "dumpsys", "package", HELPER_PACKAGE],
                        timeout=8,
                    )
                    match = re.search(r"versionName=([^\s]+)", dump.stdout or "")
                    version = match.group(1) if match else None
                text = (
                    f"افزونه گوشی: نصب‌شده (نسخهٔ {version or '؟'})"
                    if installed
                    else "افزونه گوشی: نصب نشده"
                )
                helper_ready = installed and (version is None or version == HELPER_VERSION)
                self.helper_status.emit(text)
                if not helper_ready and auto_update:
                    self.log_line.emit(
                        "[manager] افزونهٔ گوشی قدیمی یا نصب‌نشده است؛ هنگام اتصال به‌روزرسانی می‌شود."
                    )
            except (OSError, subprocess.TimeoutExpired):
                pass

        threading.Thread(target=worker, daemon=True).start()

    def helper_label_set(self, text: str) -> None:
        self.helper_label.setText(text)

    # -------------------------------------------------------------- connect

    def toggle_connection(self) -> None:
        if self.proc.is_running():
            self.stop_scrcpy()
        else:
            self.start_scrcpy()

    def auto_connect(self) -> None:
        device = self.current_device()
        if device and device.usable:
            self.start_scrcpy()
        else:
            self.append_output("[manager] --connect: دستگاه آماده‌ای پیدا نشد.")

    def start_scrcpy(self) -> None:
        device = self.current_device()
        if not device or not device.usable:
            return
        exe = self.base / "scrcpy.exe"
        if not exe.exists():
            QMessageBox.critical(
                self,
                "فایل اجرایی پیدا نشد",
                f"scrcpy.exe در مسیر زیر پیدا نشد:\n{self.base}",
            )
            return

        self._save_settings()
        self._user_stopped = False
        self._connected_once = False
        self.connect_button.setEnabled(False)
        self._set_status("در حال آماده‌سازی…", "busy")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            current_ime = self._query_ime(device.serial)
            saved_ime = self.settings.value("original_ime", "", type=str) or None
            if current_ime and current_ime != HELPER_IME:
                self.original_ime = current_ime
                self.settings.setValue("original_ime", current_ime)
            elif saved_ime and saved_ime != HELPER_IME:
                self.original_ime = saved_ime
            else:
                self.original_ime = self._first_non_helper_ime(device.serial)
                if self.original_ime:
                    self.settings.setValue("original_ime", self.original_ime)
            self._ensure_helper(device.serial)
        finally:
            QApplication.restoreOverrideCursor()

        args = self._build_args(device)
        self.append_output("[manager] " + " ".join([str(exe), *args]))
        self._set_status("در حال اتصال…", "busy")
        self.proc.start(exe, args, self.base)

    def _ensure_helper(self, serial: str) -> None:
        adb = self.adb()
        apk = self.base / "scrcpy-bridge.apk"
        if not adb or not apk.exists():
            self.append_output("[manager] افزونهٔ گوشی در بستهٔ برنامه پیدا نشد.")
            return

        installed = False
        version = None
        try:
            result = hidden_run(
                [adb, "-s", serial, "shell", "pm", "path", HELPER_PACKAGE], timeout=8
            )
            installed = "package:" in (result.stdout or "")
            if installed:
                dump = hidden_run(
                    [adb, "-s", serial, "shell", "dumpsys", "package", HELPER_PACKAGE],
                    timeout=8,
                )
                match = re.search(r"versionName=([^\s]+)", dump.stdout or "")
                version = match.group(1) if match else None
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.append_output(f"[manager] بررسی افزونه ناموفق بود: {exc}")
            return

        if installed and version == HELPER_VERSION:
            self.helper_label.setText(f"افزونه گوشی: نصب‌شده (نسخهٔ {version})")
            self._helper_checked_serial = serial
            return
        if not self.autoupdate_check.isChecked() and not installed:
            self.append_output("[manager] افزونه نصب نیست؛ تایپ فارسی و پیست فایل ممکن است کار نکند.")
            return

        self.append_output("[manager] در حال نصب افزونهٔ گوشی…")
        self.helper_label.setText("افزونه گوشی: در حال نصب…")
        try:
            result = hidden_run(
                [adb, "-s", serial, "install", "-r", str(apk)], timeout=120
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.append_output(f"[manager] نصب افزونه ناموفق بود: {exc}")
            return

        output = (result.stdout or "") + (result.stderr or "")
        for line in output.strip().splitlines():
            self.append_output("[manager] " + line.strip())
        if result.returncode == 0 and "Success" in output:
            self.helper_label.setText(f"افزونه گوشی: نصب‌شده (نسخهٔ {HELPER_VERSION})")
            self._helper_checked_serial = serial
        else:
            self.append_output("[manager] نصب افزونه انجام نشد؛ برنامه بدون افزونه ادامه می‌دهد.")

    def _build_args(self, device: Device) -> list[str]:
        args = [
            "--serial",
            device.serial,
            "--window-title",
            f"Scrcpy — {device.model.replace('_', ' ')}",
        ]
        bitrate = self.bitrate_combo.currentData()
        if bitrate and bitrate != "8M":
            args.append(f"--video-bit-rate={bitrate}")
        max_size = self.size_combo.currentData()
        if max_size and max_size != "0":
            args.append(f"--max-size={max_size}")
        if not self.audio_check.isChecked():
            args.append("--no-audio")
        if not self.clipboard_check.isChecked():
            args.append("--no-clipboard-autosync")
        keyboard = self.keyboard_combo.currentData()
        if keyboard and keyboard != "sdk":
            args.append(f"--keyboard={keyboard}")
        if self.fullscreen_check.isChecked():
            args.append("--fullscreen")
        if self.top_check.isChecked():
            args.append("--always-on-top")
        if self.awake_check.isChecked():
            args.append("--stay-awake")
        if self.screen_off_check.isChecked():
            args.append("--turn-screen-off")
        # Advanced users may pass extra scrcpy options after a literal "--".
        if "--" in sys.argv:
            args.extend(sys.argv[sys.argv.index("--") + 1:])
        return args

    def stop_scrcpy(self) -> None:
        self._user_stopped = True
        self._set_status("در حال قطع اتصال…", "busy")
        self.proc.terminate()

    def on_process_started(self) -> None:
        self.connect_button.setEnabled(True)
        self.connect_button.setText("قطع اتصال")
        self.connect_button.setObjectName("Danger")
        self._restyle(self.connect_button)
        self.device_combo.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self._set_settings_enabled(False)

    def on_process_finished(self, code: int) -> None:
        self.connect_button.setText("اتصال")
        self.connect_button.setObjectName("Primary")
        self._restyle(self.connect_button)
        self.device_combo.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self._set_settings_enabled(True)
        self._set_status("وصل نشده", "idle")
        self.append_output(f"[manager] scrcpy بسته شد (کد خروج {code}).")
        QTimer.singleShot(600, self._restore_ime_after_exit)
        if code != 0 and not self._user_stopped:
            QMessageBox.warning(
                self,
                "پایان غیرمنتظره",
                "ارتباط با گوشی قطع شد. گزارش اجرا را برای جزئیات بررسی کنید.",
            )
        self._user_stopped = False

    def on_process_failed(self, message: str) -> None:
        self.connect_button.setText("اتصال")
        self.connect_button.setObjectName("Primary")
        self._restyle(self.connect_button)
        self.connect_button.setEnabled(True)
        self.device_combo.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self._set_settings_enabled(True)
        self._set_status("خطا", "err")
        QMessageBox.critical(self, "اجرای scrcpy ناموفق بود", message)

    def _restyle(self, widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _set_settings_enabled(self, enabled: bool) -> None:
        for widget in (
            self.bitrate_combo,
            self.size_combo,
            self.keyboard_combo,
            self.audio_check,
            self.clipboard_check,
            self.fullscreen_check,
            self.top_check,
            self.awake_check,
            self.screen_off_check,
            self.autoupdate_check,
            self.restore_ime_check,
            self.helper_button,
            self.restore_button,
        ):
            widget.setEnabled(enabled)

    # ------------------------------------------------------------- keyboard

    def _query_ime(self, serial: str) -> str | None:
        adb = self.adb()
        if not adb:
            return None
        try:
            result = hidden_run(
                [adb, "-s", serial, "shell", "settings", "get", "secure", "default_input_method"],
                timeout=8,
            )
            value = (result.stdout or "").strip()
            return value if value and value != "null" else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def _first_non_helper_ime(self, serial: str) -> str | None:
        adb = self.adb()
        if not adb:
            return None
        try:
            result = hidden_run(
                [adb, "-s", serial, "shell", "ime", "list", "-s"], timeout=8
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        for line in (result.stdout or "").splitlines():
            value = line.strip()
            if value and value != HELPER_IME:
                return value
        return None

    def _restore_ime_after_exit(self) -> None:
        if self.proc.is_running() or not self.restore_ime_check.isChecked():
            return
        self._restore_keyboard(self.original_ime)

    def restore_keyboard(self) -> None:
        if self.proc.is_running():
            return
        device = self.current_device()
        if not device:
            return
        original = self.original_ime or self.settings.value("original_ime", "", type=str) or None
        self._restore_keyboard(original, device.serial)

    def _restore_keyboard(self, original: str | None, serial: str | None = None) -> None:
        device = self.current_device()
        serial = serial or (device.serial if device else None)
        if not serial:
            return
        adb = self.adb()
        if not adb:
            return
        current = self._query_ime(serial)
        if current != HELPER_IME:
            return
        if not original or original == HELPER_IME:
            original = self._first_non_helper_ime(serial)
        if not original:
            self.append_output(
                "[manager] صفحه‌کلید اصلی ذخیره نشده است؛ از تنظیمات گوشی آن را انتخاب کنید."
            )
            return
        try:
            hidden_run([adb, "-s", serial, "shell", "ime", "set", original], timeout=10)
            self.append_output("[manager] صفحه‌کلید اصلی بازیابی شد.")
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.append_output(f"[manager] بازیابی صفحه‌کلید ناموفق بود: {exc}")

    # ---------------------------------------------------------------- helper

    def install_helper(self) -> None:
        device = self.current_device()
        if not device:
            QMessageBox.information(self, "دستگاه انتخاب نشده", "ابتدا یک دستگاه متصل انتخاب کنید.")
            return
        apk = self.base / "scrcpy-bridge.apk"
        if not apk.exists():
            QMessageBox.critical(self, "فایل افزونه پیدا نشد", str(apk))
            return

        self.append_output("[manager] نصب دستی افزونه…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._ensure_helper(device.serial)
        finally:
            QApplication.restoreOverrideCursor()

    # ------------------------------------------------------------------- log

    def append_output(self, line: str) -> None:
        if not line:
            return
        self.log_view.appendPlainText(line)
        if self._connected_once is False and (
            "Renderer:" in line or "Device connected" in line
        ):
            self._connected_once = True
            self._set_status("متصل", "ok")

    # ------------------------------------------------------------------- ui

    def _set_status(self, text: str, kind: str) -> None:
        colors = {
            "idle": ("#9aa3b5", "#181d28"),
            "ok": ("#34d399", "#0e2a21"),
            "warn": ("#fbbf24", "#2a2211"),
            "busy": ("#60a5fa", "#101f36"),
            "err": ("#f87171", "#2b1315"),
        }
        fg, bg = colors.get(kind, colors["idle"])
        self.status_pill.setText(text)
        self.status_pill.setStyleSheet(
            f"background:{bg}; color:{fg}; border-radius:11px; padding:5px 14px; font-weight:700;"
        )

    def show_help(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("راهنما")
        dialog.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        dialog.resize(620, 560)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(
            """
            <div dir="rtl" style="font-family:'Segoe UI'; line-height:1.7;">
              <h2>راهنمای سریع</h2>
              <h3>پیش‌نیازها</h3>
              <ol>
                <li>در گوشی، Developer options و «اشکال‌زدایی USB» را فعال کنید.</li>
                <li>کابل USB را وصل کنید و پنجرهٔ تأیید RSA را روی گوشی Allow کنید.</li>
                <li>در برخی گوشی‌های شیائومی، گزینهٔ «USB debugging (Security settings)» هم لازم است.</li>
              </ol>
              <h3>تایپ فارسی</h3>
              <p>حالت صفحه‌کلید را روی <b>SDK</b> بگذارید. برنامه به‌طور خودکار صفحه‌کلید همراه را فعال می‌کند
              و پس از خروج، صفحه‌کلید اصلی گوشی را برمی‌گرداند. در صورت نیاز دکمهٔ «بازیابی صفحه‌کلید» را بزنید.</p>
              <h3>کلیپ‌بورد</h3>
              <p>متن، عکس، ویدیو و فایل بین ویندوز و گوشی رد و بدل می‌شوند. در پنجرهٔ اسکرین‌کپی:</p>
              <ul>
                <li><b>Ctrl+V</b> — چسباندن محتوای کلیپ‌بورد ویندوز در گوشی</li>
                <li><b>Ctrl+C / Ctrl+X</b> — کپی محتوای انتخاب‌شدهٔ گوشی به ویندوز</li>
              </ul>
              <p>برای فایل‌های بزرگ، انتقال ممکن است چند ثانیه طول بکشد؛ گزارش اجرا را ببینید.</p>
              <h3>میان‌برهای پرکاربرد اسکرین‌کپی</h3>
              <table cellspacing="4">
                <tr><td><b>Alt+H</b></td><td>خانه</td></tr>
                <tr><td><b>Alt+B</b></td><td>بازگشت</td></tr>
                <tr><td><b>Alt+S</b></td><td>تغییر برنامه</td></tr>
                <tr><td><b>Alt+P</b></td><td>روشن/خاموش کردن صفحه</td></tr>
                <tr><td><b>Alt+O</b></td><td>خاموش کردن نمایشگر گوشی</td></tr>
                <tr><td><b>Alt+F</b></td><td>تمام‌صفحه</td></tr>
                <tr><td><b>Alt+Up / Alt+Down</b></td><td>کم/زیاد کردن صدا</td></tr>
              </table>
              <h3>عیب‌یابی</h3>
              <p>اگر دستگاه «تأییدنشده» است، در Developer options گزینهٔ
              «Revoke USB debugging authorizations» را بزنید و کابل را دوباره وصل کنید.</p>
            </div>
            """
        )
        layout.addWidget(browser)
        close_button = QPushButton("بستن")
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button, 0, Qt.AlignmentFlag.AlignLeft)
        dialog.exec()

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            f"دربارهٔ {APP_NAME}",
            f"<div dir='rtl' style='font-family:Segoe UI'>"
            f"<h3>{APP_NAME} {APP_VERSION}</h3>"
            f"<p>رابط فارسی برای scrcpy {SCRCPY_VERSION}</p>"
            f"<p>ساخته‌شده با Qt for Python و scrcpy.</p>"
            f"<p>مجوز scrcpy: Apache 2.0</p></div>",
        )

    def closeEvent(self, event) -> None:
        self.refresh_timer.stop()
        if self.proc.is_running():
            self._user_stopped = True
            self.proc.terminate()
            deadline = time.time() + 3.0
            while self.proc.is_running() and time.time() < deadline:
                time.sleep(0.1)
            if self.proc.is_running():
                try:
                    self.proc._proc.kill()
                except (AttributeError, OSError):
                    pass
        if self.restore_ime_check.isChecked():
            self._restore_keyboard(self.original_ime)
        event.accept()


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    role = QPalette.ColorRole
    group = QPalette.ColorGroup
    palette.setColor(role.Window, QColor("#0b0d12"))
    palette.setColor(role.WindowText, QColor("#e6e8ee"))
    palette.setColor(role.Base, QColor("#0f131b"))
    palette.setColor(role.AlternateBase, QColor("#141821"))
    palette.setColor(role.ToolTipBase, QColor("#141821"))
    palette.setColor(role.ToolTipText, QColor("#e6e8ee"))
    palette.setColor(role.Text, QColor("#e6e8ee"))
    palette.setColor(role.Button, QColor("#1c2230"))
    palette.setColor(role.ButtonText, QColor("#e6e8ee"))
    palette.setColor(role.BrightText, QColor("#ffffff"))
    palette.setColor(role.Highlight, QColor("#2f6fed"))
    palette.setColor(role.HighlightedText, QColor("#ffffff"))
    palette.setColor(group.Disabled, role.Text, QColor("#5c6475"))
    palette.setColor(group.Disabled, role.ButtonText, QColor("#5c6475"))
    app.setPalette(palette)

    app.setStyleSheet(
        """
        QWidget { font-family: "Segoe UI"; font-size: 10pt; }
        QWidget#Root { background: #0b0d12; }
        QFrame#Card { background: #121722; border: 1px solid #1f2634; border-radius: 14px; }
        QLabel { background: transparent; color: #e6e8ee; }
        QLabel#Title { font-size: 19pt; font-weight: 800; letter-spacing: 0.2px; }
        QLabel#Subtitle { color: #8a93a6; font-size: 9.5pt; }
        QLabel#Muted { color: #8a93a6; }
        QLabel#Hint { color: #fbbf24; font-size: 9pt; }
        QLabel#CardTitle { font-size: 11pt; font-weight: 700; }
        QPushButton {
            background: #1b2230; border: 1px solid #2a3344; border-radius: 9px;
            padding: 8px 14px; color: #dfe5ef;
        }
        QPushButton:hover { background: #232b3c; border-color: #36415a; }
        QPushButton:pressed { background: #19202c; }
        QPushButton:disabled { color: #5c6475; background: #151a24; border-color: #1f2634; }
        QPushButton#Primary {
            background: #2f6fed; border: 1px solid #2f6fed; color: white; font-weight: 700;
            padding: 10px 20px;
        }
        QPushButton#Primary:hover { background: #3b7bf5; }
        QPushButton#Danger {
            background: #b23a30; border: 1px solid #c4473c; color: white; font-weight: 700;
            padding: 10px 20px;
        }
        QPushButton#Danger:hover { background: #c4473c; }
        QPushButton#Ghost { background: transparent; border: 1px solid #2a3344; }
        QPushButton#Ghost:hover { background: #1b2230; }
        QComboBox {
            background: #0f131b; border: 1px solid #2a3344; border-radius: 9px;
            padding: 7px 10px; min-height: 20px;
        }
        QComboBox:hover { border-color: #3a4660; }
        QComboBox QAbstractItemView {
            background: #141821; border: 1px solid #2a3344;
            selection-background-color: #2f6fed; selection-color: white; outline: none;
        }
        QCheckBox { spacing: 8px; color: #cfd6e4; }
        QPlainTextEdit {
            background: #090b10; border: 1px solid #1f2634; border-radius: 10px;
            color: #c7d0e0; selection-background-color: #2f6fed;
            font-family: "Cascadia Mono", "Consolas", monospace; font-size: 9pt;
            padding: 8px;
        }
        QScrollArea { background: transparent; border: none; }
        QScrollArea > QWidget > QWidget, QWidget#ScrollInner { background: transparent; }
        QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
        QScrollBar::handle:vertical {
            background: #2a3344; border-radius: 4px; min-height: 28px;
        }
        QScrollBar::handle:vertical:hover { background: #3a4660; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
        QToolTip { background: #141821; color: #e6e8ee; border: 1px solid #2a3344; padding: 6px; }
        QMessageBox { background: #121722; }
        QTextBrowser { background: #121722; color: #e6e8ee; border: 1px solid #1f2634; border-radius: 10px; }
        """
    )


def apply_dark_title_bar(window: QMainWindow) -> None:
    """Ask DWM to render the native title bar dark on Windows 10/11."""
    if os.name != "nt":
        return
    try:
        import ctypes

        hwnd = int(window.winId())
        enabled = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )
            if result == 0:
                break
    except Exception:
        pass


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("ScrcpyManager")
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    apply_theme(app)

    window = ManagerWindow()
    window.show()
    QTimer.singleShot(0, lambda: apply_dark_title_bar(window))
    if "--connect" in sys.argv[1:]:
        QTimer.singleShot(1800, window.auto_connect)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
