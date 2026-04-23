"""Wispr Flow-style Settings modal — category sidebar + content pane.

Layout:
  ┌────────────────────────┬──────────────────────────────────────┐
  │  SETTINGS              │  Account                             │
  │  ▸ Voice               │                                      │
  │  ▸ Guidance            │  Email     user@email.com            │
  │                        │                                      │
  │  ACCOUNT               │  Profile   ●                         │
  │  ● Account             │                                      │
  │                        │  [Sign out]  [Delete account]  [Save]│
  └────────────────────────┴──────────────────────────────────────┘
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QVBoxLayout, QWidget, QLabel, QPushButton,
    QFrame, QStackedWidget, QSlider, QComboBox, QCheckBox,
    QMessageBox, QSizePolicy,
)

from gui.theme import get_qss, current_palette, FONT_SERIF
from settings import settings, DEFAULTS


class _NavItem(QPushButton):
    def __init__(self, label: str, parent=None):
        super().__init__(f"  {label}", parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(36)
        self.setStyleSheet(
            "QPushButton { text-align: left; background: transparent; border: none; "
            "padding: 6px 16px; font-size: 13px; color: #7A7268; border-radius: 8px; }"
            "QPushButton:hover { background: #FAF7F0; color: #1C1A17; }"
            "QPushButton:checked { background: #F3EEFF; color: #7C3AED; font-weight: 600; }"
        )


class _SectionLabel(QLabel):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setStyleSheet(
            "font-size: 11px; font-weight: 600; color: #7A7268; "
            "letter-spacing: 1px; padding: 16px 16px 6px 16px; background: transparent;"
        )


class _FormRow(QWidget):
    """Label on the left, control on the right — Wispr style."""
    def __init__(self, label: str, control: QWidget, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 8, 0, 8)
        row.setSpacing(20)
        lbl = QLabel(label)
        lbl.setMinimumWidth(180)
        lbl.setStyleSheet("font-size: 14px;")
        row.addWidget(lbl)
        row.addWidget(control, 1)


class _SliderWithValue(QWidget):
    def __init__(self, minimum, maximum, value, suffix="", on_change=None):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setMinimum(minimum)
        self._slider.setMaximum(maximum)
        self._slider.setValue(value)
        self._label = QLabel(f"{value}{suffix}")
        self._label.setMinimumWidth(50)
        self._label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._suffix = suffix
        self._slider.valueChanged.connect(lambda v: (
            self._label.setText(f"{v}{suffix}"),
            on_change(v) if on_change else None,
        ))
        layout.addWidget(self._slider, 1)
        layout.addWidget(self._label)


# ─────────────────────────────────────────────────────────────────────
# Content pages
# ─────────────────────────────────────────────────────────────────────

class _VoicePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 32, 40, 32)
        layout.setSpacing(4)
        title = QLabel("Voice")
        title.setStyleSheet(f"font-family: {FONT_SERIF}; font-size: 26px;")
        layout.addWidget(title)
        layout.addSpacing(16)

        # Mic sensitivity
        layout.addWidget(_FormRow("Microphone sensitivity",
            _SliderWithValue(200, 1500, settings.get("mic_threshold_normal"),
                             on_change=lambda v: settings.set("mic_threshold_normal", v))))
        # Recording sensitivity
        layout.addWidget(_FormRow("Recording sensitivity",
            _SliderWithValue(800, 3000, settings.get("mic_threshold_exclusive"),
                             on_change=lambda v: settings.set("mic_threshold_exclusive", v))))
        # TTS voice
        combo = QComboBox()
        combo.addItems(["en-US-AriaNeural", "en-US-JennyNeural", "en-US-GuyNeural",
                         "en-GB-SoniaNeural", "en-GB-RyanNeural", "en-AU-NatashaNeural"])
        idx = combo.findText(settings.get("tts_voice"))
        if idx >= 0: combo.setCurrentIndex(idx)
        combo.currentTextChanged.connect(lambda v: settings.set("tts_voice", v))
        layout.addWidget(_FormRow("TTS voice", combo))

        # TTS speed
        layout.addWidget(_FormRow("TTS speed",
            _SliderWithValue(-50, 50, settings.get("tts_rate"), suffix="%",
                             on_change=lambda v: settings.set("tts_rate", v))))
        layout.addStretch(1)


class _GuidancePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 32, 40, 32)
        layout.setSpacing(4)
        title = QLabel("Guidance")
        title.setStyleSheet(f"font-family: {FONT_SERIF}; font-size: 26px;")
        layout.addWidget(title)
        layout.addSpacing(16)

        layout.addWidget(_FormRow("Click radius",
            _SliderWithValue(40, 200, settings.get("click_radius"), suffix=" px",
                             on_change=lambda v: settings.set("click_radius", v))))

        layout.addWidget(_FormRow("Text-input advance",
            _SliderWithValue(10, 40, int(settings.get("text_input_advance_sec") * 10),
                             on_change=lambda v: settings.set("text_input_advance_sec", v / 10.0))))

        vision = QCheckBox("Enabled")
        vision.setChecked(settings.get("vision_fallback_enabled"))
        vision.stateChanged.connect(lambda s: settings.set("vision_fallback_enabled", bool(s)))
        layout.addWidget(_FormRow("Vision fallback", vision))

        browser = QCheckBox("Enabled")
        browser.setChecked(settings.get("browser_context_enabled"))
        browser.stateChanged.connect(lambda s: settings.set("browser_context_enabled", bool(s)))
        layout.addWidget(_FormRow("Browser page context", browser))
        layout.addStretch(1)


class _AccountPage(QWidget):
    def __init__(self, auth_client=None, parent=None):
        super().__init__(parent)
        self._auth = auth_client
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 32, 40, 32)
        layout.setSpacing(4)
        title = QLabel("Account")
        title.setStyleSheet(f"font-family: {FONT_SERIF}; font-size: 26px;")
        layout.addWidget(title)
        layout.addSpacing(20)

        # Email (read-only)
        email = self._auth.email if self._auth else "Not signed in"
        email_lbl = QLabel(email)
        email_lbl.setStyleSheet("font-size: 14px; color: #1C1A17;")
        layout.addWidget(_FormRow("Email", email_lbl))

        # Profile picture placeholder
        initial = email[0].upper() if email and email != "Not signed in" else "?"
        avatar = QLabel(initial)
        avatar.setFixedSize(40, 40)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setStyleSheet(
            "background: #7C3AED; color: white; border-radius: 20px; "
            "font-weight: 600; font-size: 18px;"
        )
        layout.addWidget(_FormRow("Profile picture", avatar))

        layout.addStretch(1)

        # Footer: Sign out + Delete account + Save
        footer = QHBoxLayout()
        footer.setSpacing(12)

        signout_btn = QPushButton("Sign out")
        signout_btn.setMinimumHeight(38)
        signout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        signout_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 10px; padding: 8px 20px; font-size: 13px; }"
            "QPushButton:hover { background: #2E2A25; }"
        )
        signout_btn.clicked.connect(self._sign_out)

        wipe_btn = QPushButton("Delete all my data")
        wipe_btn.setMinimumHeight(38)
        wipe_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        wipe_btn.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid #DC2626; "
            "color: #DC2626; border-radius: 10px; padding: 8px 20px; font-size: 13px; }"
            "QPushButton:hover { background: #DC2626; color: white; }"
        )
        wipe_btn.clicked.connect(self._wipe_data)

        footer.addWidget(signout_btn)
        footer.addWidget(wipe_btn)
        footer.addStretch(1)

        save_btn = QPushButton("Save")
        save_btn.setMinimumHeight(38)
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 10px; padding: 8px 24px; font-size: 13px; font-weight: 600; }"
            "QPushButton:hover { background: #2E2A25; }"
        )
        save_btn.clicked.connect(lambda: settings.save())
        footer.addWidget(save_btn)

        layout.addLayout(footer)

    def _sign_out(self):
        """Sign out, close the main window + modal, return to the auth
        screen. The process keeps running so voice + overlay stay alive
        during the transition."""
        # Walk up to find the SettingsModal (QDialog) and its parent main window
        modal = self
        while modal is not None and not isinstance(modal, QDialog):
            modal = modal.parent()
        main_window = modal.parent() if modal is not None else None

        # Close the modal first so focus returns cleanly before the
        # main window gets torn down.
        if modal is not None:
            try:
                modal.accept()
            except Exception:
                modal.close()

        try:
            from gui.main_window import get_app_module
            app = get_app_module()
            if app is not None and hasattr(app, "sign_out_and_show_auth"):
                app.sign_out_and_show_auth(main_window)
                return
        except Exception as e:
            print(f"[settings] signout routing failed: {e}", flush=True)

        # Fallback: old behavior if something went wrong
        if self._auth:
            self._auth.sign_out()
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()

    def _wipe_data(self):
        """Nuke all local + cloud routines and learned data."""
        reply = QMessageBox.warning(
            self,
            "Delete all my data?",
            "This will permanently delete all your routines and learned data, "
            "both on this device and in the cloud. This can't be undone.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            from gui.main_window import get_app_module
            app = get_app_module()
            if app is not None and hasattr(app, "wipe_all_data"):
                app.wipe_all_data()
        except Exception as e:
            print(f"[settings] wipe failed: {e}", flush=True)
            QMessageBox.warning(self, "Couldn't wipe data", str(e))
            return
        QMessageBox.information(
            self,
            "Done",
            "All your routines and learned data have been deleted.",
        )


# ─────────────────────────────────────────────────────────────────────
# Main settings modal
# ─────────────────────────────────────────────────────────────────────

class SettingsModal(QDialog):
    def __init__(self, parent=None, auth_client=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumSize(780, 520)
        self.resize(850, 560)
        self.setModal(True)

        p = current_palette(settings.get("theme"))
        self.setStyleSheet(f"""
            QDialog {{ background: {p.bg}; }}
            QLabel {{ background: transparent; color: {p.text}; }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Left sidebar ──
        sidebar = QWidget()
        sidebar.setFixedWidth(200)
        sidebar.setStyleSheet(f"background: {p.bg}; border-right: 1px solid {p.border};")
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(0, 12, 0, 12)
        sl.setSpacing(0)

        sl.addWidget(_SectionLabel("SETTINGS"))

        self._navs = []
        pages = ["Voice", "Guidance"]
        for i, name in enumerate(pages):
            btn = _NavItem(name)
            btn.clicked.connect(lambda _, idx=i: self._switch(idx))
            sl.addWidget(btn)
            self._navs.append(btn)

        sl.addWidget(_SectionLabel("ACCOUNT"))

        acct_btn = _NavItem("Account")
        acct_btn.clicked.connect(lambda: self._switch(len(pages)))
        sl.addWidget(acct_btn)
        self._navs.append(acct_btn)

        sl.addStretch(1)

        # Version
        ver = QLabel("Ruby v1.0.0")
        ver.setStyleSheet("color: #B8B0A3; font-size: 11px; padding: 8px 16px;")
        sl.addWidget(ver)

        layout.addWidget(sidebar)

        # ── Content stack ──
        self._stack = QStackedWidget()
        self._stack.setStyleSheet(f"background: {p.surface};")
        self._stack.addWidget(_VoicePage())
        self._stack.addWidget(_GuidancePage())
        self._stack.addWidget(_AccountPage(auth_client=auth_client))
        layout.addWidget(self._stack, 1)

        # Default to Voice
        self._switch(0)

    def _switch(self, idx: int):
        self._stack.setCurrentIndex(idx)
        for i, nav in enumerate(self._navs):
            nav.setChecked(i == idx)
