"""OTP entry screen — shown after signup when Supabase requires email
confirmation. Six single-digit boxes, auto-advance on type, paste-aware,
with a Resend link.

Emits:
  verified(dict)  — user dict on successful verification
  back()          — user clicked the back arrow (return to signup form)
"""

from PySide6.QtCore import Qt, Signal, QThread, QTimer
from PySide6.QtGui import QIntValidator, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QMessageBox,
)

from gui.theme import FONT_SERIF


class _OtpWorker(QThread):
    finished = Signal(bool, str)  # ok, err

    def __init__(self, fn, *args):
        super().__init__()
        self._fn = fn
        self._args = args

    def run(self):
        try:
            ok, err = self._fn(*self._args)
            self.finished.emit(bool(ok), err or "")
        except Exception as e:
            self.finished.emit(False, str(e))


class _DigitBox(QLineEdit):
    """Single-digit box with auto-advance. Emits `back_requested` when the
    user hits Backspace on an empty box (so focus moves left)."""
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMaxLength(1)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setValidator(QIntValidator(0, 9, self))
        self.setFixedSize(48, 54)
        f = QFont()
        f.setPointSize(18)
        f.setBold(True)
        self.setFont(f)
        self.setStyleSheet(
            "QLineEdit { border: 1px solid #E0DBD3; border-radius: 10px; "
            "background: white; color: #1C1A17; }"
            "QLineEdit:focus { border: 1px solid #7C3AED; }"
        )

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Backspace and not self.text():
            self.back_requested.emit()
            return
        super().keyPressEvent(event)


class OtpScreen(QWidget):
    verified = Signal(dict)
    back = Signal()

    def __init__(self, auth_client, email: str, parent=None):
        super().__init__(parent)
        self._auth = auth_client
        self._email = email
        self._worker: _OtpWorker | None = None
        self._resend_cooldown = 0  # seconds remaining before resend allowed

        layout = QVBoxLayout(self)
        layout.setContentsMargins(48, 40, 48, 32)
        layout.setSpacing(0)

        # Back arrow (small, top-left)
        back_btn = QPushButton("←  Back")
        back_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; "
            "color: #7A7268; font-size: 13px; text-align: left; padding: 0; }"
            "QPushButton:hover { color: #1C1A17; }"
        )
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.clicked.connect(self.back.emit)
        layout.addWidget(back_btn)
        layout.addSpacing(24)

        # Headline
        headline = QLabel("Check your email")
        headline.setStyleSheet(
            f"font-family: {FONT_SERIF}; font-size: 28px; font-weight: 600; "
            "background: transparent; padding: 4px 0 6px 0;"
        )
        headline.setMinimumHeight(50)
        layout.addWidget(headline)
        layout.addSpacing(6)

        sub = QLabel(
            f"We sent a 6-digit code to <b>{email}</b>. "
            "Enter it below to finish creating your account."
        )
        sub.setStyleSheet("color: #7A7268; font-size: 14px; background: transparent;")
        sub.setWordWrap(True)
        layout.addWidget(sub)
        layout.addSpacing(28)

        # 6 digit boxes
        digits_row = QHBoxLayout()
        digits_row.setSpacing(10)
        digits_row.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._digits: list[_DigitBox] = []
        for i in range(6):
            d = _DigitBox(self)
            d.textChanged.connect(lambda t, idx=i: self._on_digit_changed(idx, t))
            d.back_requested.connect(lambda idx=i: self._focus_prev(idx))
            digits_row.addWidget(d)
            self._digits.append(d)
        layout.addLayout(digits_row)
        layout.addSpacing(12)

        # Error label
        self._error = QLabel("")
        self._error.setStyleSheet(
            "color: #DC2626; font-size: 12px; background: transparent;"
        )
        self._error.setWordWrap(True)
        self._error.hide()
        layout.addWidget(self._error)
        layout.addSpacing(12)

        # Verify button
        self._verify_btn = QPushButton("Verify and continue")
        self._verify_btn.setMinimumHeight(46)
        self._verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._verify_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 12px; font-size: 15px; font-weight: 600; }"
            "QPushButton:hover { background: #2E2A25; }"
            "QPushButton:disabled { background: #8A8070; }"
        )
        self._verify_btn.clicked.connect(self._verify)
        layout.addWidget(self._verify_btn)
        layout.addSpacing(20)

        # Resend link (centered) + cooldown timer
        resend_row = QHBoxLayout()
        resend_row.addStretch(1)
        self._resend_btn = QPushButton("Didn't get it? Resend code")
        self._resend_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; "
            "color: #7C3AED; font-size: 13px; padding: 0; }"
            "QPushButton:hover { text-decoration: underline; }"
            "QPushButton:disabled { color: #B3AA9E; }"
        )
        self._resend_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._resend_btn.clicked.connect(self._resend)
        resend_row.addWidget(self._resend_btn)
        resend_row.addStretch(1)
        layout.addLayout(resend_row)

        layout.addStretch(1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick_cooldown)

        # Auto-focus the first box
        QTimer.singleShot(100, self._digits[0].setFocus)

    # ── Digit navigation ───────────────────────────────────────────

    def _on_digit_changed(self, idx: int, text: str):
        # Paste path: if user pasted a whole 6-digit code into one box,
        # distribute it across all boxes.
        clean = "".join(ch for ch in text if ch.isdigit())
        if len(clean) > 1:
            for j, ch in enumerate(clean[:6]):
                if j < len(self._digits):
                    self._digits[j].blockSignals(True)
                    self._digits[j].setText(ch)
                    self._digits[j].blockSignals(False)
            # Move focus to first empty or last
            target = min(len(clean), 5)
            self._digits[target].setFocus()
            if self._full_code_entered():
                self._verify()
            return
        # Single-char path
        if clean and idx < 5:
            self._digits[idx + 1].setFocus()
        # Auto-submit when all 6 filled
        if idx == 5 and clean and self._full_code_entered():
            self._verify()

    def _focus_prev(self, idx: int):
        if idx > 0:
            self._digits[idx - 1].setFocus()
            self._digits[idx - 1].selectAll()

    def _full_code_entered(self) -> bool:
        return all(d.text().strip() for d in self._digits)

    def _collect_code(self) -> str:
        return "".join(d.text().strip() for d in self._digits)

    # ── Verify ────────────────────────────────────────────────────

    def _verify(self):
        code = self._collect_code()
        if len(code) != 6:
            self._show_error("Enter all 6 digits.")
            return
        self._verify_btn.setEnabled(False)
        self._verify_btn.setText("Verifying...")
        self._error.hide()
        self._worker = _OtpWorker(self._auth.verify_email_otp, self._email, code)
        self._worker.finished.connect(self._on_verify_result)
        self._worker.start()

    def _on_verify_result(self, ok: bool, err: str):
        self._verify_btn.setEnabled(True)
        self._verify_btn.setText("Verify and continue")
        if ok:
            self.verified.emit(self._auth.user or {})
        else:
            self._show_error(err or "Invalid code. Check your email and try again.")
            # Clear and refocus first box for another attempt
            for d in self._digits:
                d.clear()
            self._digits[0].setFocus()

    # ── Resend ────────────────────────────────────────────────────

    def _resend(self):
        self._resend_btn.setEnabled(False)
        self._error.hide()
        self._worker = _OtpWorker(self._auth.resend_email_otp, self._email)
        self._worker.finished.connect(self._on_resend_result)
        self._worker.start()

    def _on_resend_result(self, ok: bool, err: str):
        if not ok:
            self._show_error(err or "Could not resend. Try again later.")
            self._resend_btn.setEnabled(True)
            return
        # 30s cooldown
        self._resend_cooldown = 30
        self._resend_btn.setText("Code sent — you can resend in 30s")
        self._timer.start(1000)

    def _tick_cooldown(self):
        self._resend_cooldown -= 1
        if self._resend_cooldown <= 0:
            self._timer.stop()
            self._resend_btn.setText("Didn't get it? Resend code")
            self._resend_btn.setEnabled(True)
        else:
            self._resend_btn.setText(f"Code sent — you can resend in {self._resend_cooldown}s")

    def _show_error(self, msg: str):
        self._error.setText(msg)
        self._error.show()
