"""Forgot-password screen — two stages in one widget:

  Stage 1: enter email → send recovery code (POST /api/auth/forgot-password).
  Stage 2: enter 6-digit code + new password → reset + sign in
           (POST /api/auth/reset-password).

Emits:
  reset_done(dict) — user dict after a successful reset-and-sign-in
  back()           — user clicked the back arrow (return to signin form)
"""

from PySide6.QtCore import Qt, Signal, QThread, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QStackedWidget,
)

from gui.theme import FONT_SERIF
from gui.auth.password_input import PasswordInput


class _BgWorker(QThread):
    finished = Signal(bool, str)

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


class ForgotPasswordScreen(QWidget):
    reset_done = Signal(dict)
    back = Signal()

    def __init__(self, auth_client, parent=None):
        super().__init__(parent)
        self._auth = auth_client
        self._email = ""
        self._worker: _BgWorker | None = None
        self._resend_cooldown = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(48, 40, 48, 32)
        outer.setSpacing(0)

        # Back arrow (always visible)
        back_btn = QPushButton("←  Back to sign in")
        back_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; "
            "color: #7A7268; font-size: 13px; text-align: left; padding: 0; }"
            "QPushButton:hover { color: #1C1A17; }"
        )
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.clicked.connect(self.back.emit)
        outer.addWidget(back_btn)
        outer.addSpacing(24)

        # Stack: [0] email form, [1] otp + new-password form
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_stage1())
        self._stack.addWidget(self._build_stage2())
        outer.addWidget(self._stack, 1)

    # ── Stage 1: enter email ────────────────────────────────────

    def _build_stage1(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        headline = QLabel("Forgot your password?")
        headline.setStyleSheet(
            f"font-family: {FONT_SERIF}; font-size: 28px; font-weight: 600; "
            "background: transparent; padding: 4px 0 6px 0; margin: 0;"
        )
        headline.setMinimumHeight(50)
        headline.setWordWrap(True)
        v.addWidget(headline)
        v.addSpacing(6)

        sub = QLabel(
            "Enter the email you used to sign up. We'll send you a "
            "6-digit code to reset your password."
        )
        sub.setStyleSheet("color: #7A7268; font-size: 14px; background: transparent;")
        sub.setWordWrap(True)
        v.addWidget(sub)
        v.addSpacing(24)

        self._email_input = QLineEdit()
        self._email_input.setPlaceholderText("Email")
        self._email_input.setMinimumHeight(44)
        self._email_input.returnPressed.connect(self._send_code)
        v.addWidget(self._email_input)
        v.addSpacing(12)

        self._err1 = QLabel("")
        self._err1.setStyleSheet("color: #DC2626; font-size: 12px; background: transparent;")
        self._err1.setWordWrap(True)
        self._err1.hide()
        v.addWidget(self._err1)
        v.addSpacing(4)

        self._send_btn = QPushButton("Send reset code")
        self._send_btn.setMinimumHeight(46)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 12px; font-size: 15px; font-weight: 600; }"
            "QPushButton:hover { background: #2E2A25; }"
            "QPushButton:disabled { background: #8A8070; }"
        )
        self._send_btn.clicked.connect(self._send_code)
        v.addWidget(self._send_btn)

        v.addStretch(1)
        return w

    def _send_code(self):
        email = self._email_input.text().strip()
        if not email or "@" not in email:
            self._show_err1("Enter a valid email address.")
            return
        self._send_btn.setEnabled(False)
        self._send_btn.setText("Sending...")
        self._err1.hide()
        self._worker = _BgWorker(self._auth.forgot_password, email)
        self._worker.finished.connect(
            lambda ok, err, em=email: self._on_code_sent(ok, err, em)
        )
        self._worker.start()

    def _on_code_sent(self, ok: bool, err: str, email: str):
        self._send_btn.setEnabled(True)
        self._send_btn.setText("Send reset code")
        if not ok:
            self._show_err1(err or "Could not send code.")
            return
        self._email = email
        self._sent_to_label.setText(
            f"We sent a 6-digit code to <b>{email}</b>. Enter it below "
            "along with your new password."
        )
        self._stack.setCurrentIndex(1)
        QTimer.singleShot(100, self._code_input.setFocus)

    def _show_err1(self, msg: str):
        self._err1.setText(msg)
        self._err1.show()

    # ── Stage 2: enter code + new password ───────────────────────

    def _build_stage2(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        headline = QLabel("Reset your password")
        headline.setStyleSheet(
            f"font-family: {FONT_SERIF}; font-size: 28px; font-weight: 600; "
            "background: transparent; padding: 4px 0 6px 0; margin: 0;"
        )
        headline.setMinimumHeight(50)
        headline.setWordWrap(True)
        v.addWidget(headline)
        v.addSpacing(6)

        self._sent_to_label = QLabel("")
        self._sent_to_label.setStyleSheet(
            "color: #7A7268; font-size: 14px; background: transparent;"
        )
        self._sent_to_label.setWordWrap(True)
        v.addWidget(self._sent_to_label)
        v.addSpacing(22)

        # 6-digit code box (one QLineEdit, simpler than the six-box variant
        # for this secondary flow — users paste codes from email here)
        code_lbl = QLabel("Verification code")
        code_lbl.setStyleSheet(
            "color: #1C1A17; font-size: 13px; font-weight: 500; "
            "background: transparent;"
        )
        v.addWidget(code_lbl)
        v.addSpacing(4)
        self._code_input = QLineEdit()
        self._code_input.setPlaceholderText("6-digit code")
        self._code_input.setMaxLength(6)
        self._code_input.setMinimumHeight(44)
        self._code_input.setStyleSheet(
            "QLineEdit { letter-spacing: 6px; font-size: 18px; font-weight: 600; }"
        )
        v.addWidget(self._code_input)
        v.addSpacing(14)

        # New password with eye toggle
        pw_lbl = QLabel("New password")
        pw_lbl.setStyleSheet(
            "color: #1C1A17; font-size: 13px; font-weight: 500; "
            "background: transparent;"
        )
        v.addWidget(pw_lbl)
        v.addSpacing(4)
        self._new_pw = PasswordInput("New password (6+ chars)")
        v.addWidget(self._new_pw)
        v.addSpacing(12)

        self._err2 = QLabel("")
        self._err2.setStyleSheet("color: #DC2626; font-size: 12px; background: transparent;")
        self._err2.setWordWrap(True)
        self._err2.hide()
        v.addWidget(self._err2)
        v.addSpacing(4)

        self._reset_btn = QPushButton("Reset password and sign in")
        self._reset_btn.setMinimumHeight(46)
        self._reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 12px; font-size: 15px; font-weight: 600; }"
            "QPushButton:hover { background: #2E2A25; }"
            "QPushButton:disabled { background: #8A8070; }"
        )
        self._reset_btn.clicked.connect(self._do_reset)
        v.addWidget(self._reset_btn)
        v.addSpacing(14)

        # Resend link with cooldown (reuses /forgot-password)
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
        v.addLayout(resend_row)
        v.addStretch(1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick_cooldown)
        return w

    def _do_reset(self):
        code = (self._code_input.text() or "").replace(" ", "").strip()
        new_pw = self._new_pw.text()
        if not code or len(code) != 6 or not code.isdigit():
            self._show_err2("Enter the 6-digit code from your email.")
            return
        if not new_pw or len(new_pw) < 6:
            self._show_err2("Password must be at least 6 characters.")
            return
        self._reset_btn.setEnabled(False)
        self._reset_btn.setText("Resetting...")
        self._err2.hide()
        self._worker = _BgWorker(
            self._auth.reset_password, self._email, code, new_pw
        )
        self._worker.finished.connect(self._on_reset_result)
        self._worker.start()

    def _on_reset_result(self, ok: bool, err: str):
        self._reset_btn.setEnabled(True)
        self._reset_btn.setText("Reset password and sign in")
        if ok:
            self.reset_done.emit(self._auth.user or {})
        else:
            self._show_err2(err or "Could not reset password.")

    def _resend(self):
        self._resend_btn.setEnabled(False)
        self._err2.hide()
        self._worker = _BgWorker(self._auth.forgot_password, self._email)
        self._worker.finished.connect(self._on_resend_result)
        self._worker.start()

    def _on_resend_result(self, ok: bool, err: str):
        if not ok:
            self._show_err2(err or "Could not resend code.")
            self._resend_btn.setEnabled(True)
            return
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

    def _show_err2(self, msg: str):
        self._err2.setText(msg)
        self._err2.show()
