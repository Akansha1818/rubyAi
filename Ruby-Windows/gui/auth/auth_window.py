"""Ruby Auth Window — Wispr Flow-inspired split-screen signin/signup.

Left column: brand + email/password form + Google button + toggle link
Right column: dark hero panel with serif tagline + rotating images (placeholder)
"""

import threading

from PySide6.QtCore import Qt, Signal, QThread, QTimer
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel,
    QLineEdit, QPushButton, QFrame, QSizePolicy, QStackedWidget,
)

from gui.theme import get_qss, current_palette, FONT_SERIF, FONT_SANS
from gui.assets import get_app_icon, get_logo_pixmap, get_google_icon
from gui.auth.hero_animated import AnimatedAuthHero
from gui.auth.password_input import PasswordInput
from gui.auth.otp_screen import OtpScreen
from gui.auth.forgot_password import ForgotPasswordScreen
from settings import settings


class _AuthWorker(QThread):
    """Run auth call off the UI thread."""
    finished = Signal(bool, str)  # ok, error_msg

    def __init__(self, fn, *args):
        super().__init__()
        self._fn = fn
        self._args = args

    def run(self):
        try:
            ok, err = self._fn(*self._args)
            self.finished.emit(ok, err)
        except Exception as e:
            self.finished.emit(False, str(e))


class _SignupWorker(QThread):
    """Signup has an extra `needs_verification` flag — separate signal."""
    finished = Signal(bool, str, bool)  # ok, err, needs_verification

    def __init__(self, fn, *args):
        super().__init__()
        self._fn = fn
        self._args = args

    def run(self):
        try:
            ok, err, needs = self._fn(*self._args)
            self.finished.emit(bool(ok), err or "", bool(needs))
        except Exception as e:
            self.finished.emit(False, str(e), False)


class AuthWindow(QMainWindow):
    """Shown on first launch (no cached session). Emits signed_in(dict)
    with the user dict when auth succeeds."""

    signed_in = Signal(dict)

    def __init__(self, auth_client, parent=None):
        super().__init__(parent)
        self._auth = auth_client
        self._is_signup = False
        self._worker = None

        self.setWindowTitle("Ruby")
        self.setWindowIcon(get_app_icon())
        self.setMinimumSize(900, 600)
        self.resize(1000, 650)
        self.setStyleSheet(get_qss(current_palette(settings.get("theme"))))

        root = QWidget()
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Left column is a stack: [0] signin/signup form, [1] OTP screen ──
        self._left_stack = QStackedWidget()
        self._left_stack.setStyleSheet(
            f"background: {current_palette(settings.get('theme')).bg};"
        )

        # ── Left column (form) ──
        left = QWidget()
        left.setStyleSheet(f"background: {current_palette(settings.get('theme')).bg};")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(48, 40, 48, 32)
        left_layout.setSpacing(0)

        # Logo (SVG glyph + "Ruby" wordmark)
        logo_row = QWidget()
        logo_row.setStyleSheet("background: transparent;")
        lr = QHBoxLayout(logo_row)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.setSpacing(10)
        logo_glyph = QLabel()
        logo_glyph.setPixmap(get_logo_pixmap(36))
        logo_glyph.setFixedSize(36, 36)
        logo_glyph.setStyleSheet("background: transparent;")
        logo_text = QLabel("Ruby")
        logo_text.setStyleSheet(
            f"font-family: {FONT_SERIF}; font-size: 22px; font-weight: bold; "
            "background: transparent;"
        )
        lr.addWidget(logo_glyph)
        lr.addWidget(logo_text)
        lr.addStretch(1)
        left_layout.addWidget(logo_row)
        left_layout.addSpacing(24)

        # Headline — serif font has large left side-bearing so we nudge
        # the label left a few px to visually align its "L" with the email
        # field's left edge. Vertical padding gives ascenders/descenders
        # room (Qt ignores CSS line-height).
        self._headline = QLabel("Let's get you started")
        self._headline.setStyleSheet(
            f"font-family: {FONT_SERIF}; font-size: 28px; font-weight: 600; "
            "background: transparent; padding: 4px 0 6px 0; margin: 0;"
        )
        self._headline.setContentsMargins(0, 0, 0, 0)
        self._headline.setIndent(0)
        self._headline.setWordWrap(True)
        self._headline.setMinimumHeight(50)
        left_layout.addWidget(self._headline)
        left_layout.addSpacing(6)

        sub = QLabel("Use your voice to drive any app on your Mac or PC.")
        sub.setStyleSheet(
            "color: #7A7268; font-size: 14px; background: transparent; "
            "padding: 0; margin: 0;"
        )
        sub.setContentsMargins(0, 0, 0, 0)
        sub.setIndent(0)
        sub.setWordWrap(True)
        left_layout.addWidget(sub)
        left_layout.addSpacing(22)

        # Email field
        self._email = QLineEdit()
        self._email.setPlaceholderText("Email")
        self._email.setMinimumHeight(44)
        left_layout.addWidget(self._email)
        left_layout.addSpacing(10)

        # Password field (with eye toggle)
        self._password = PasswordInput("Password")
        left_layout.addWidget(self._password)
        left_layout.addSpacing(10)

        # Confirm password (hidden in signin mode, with eye toggle)
        self._confirm_pw = PasswordInput("Confirm password")
        self._confirm_pw.hide()
        left_layout.addWidget(self._confirm_pw)
        left_layout.addSpacing(4)

        # Forgot-password link — only shown in signin mode, hidden in signup
        forgot_row = QHBoxLayout()
        forgot_row.addStretch(1)
        self._forgot_link = QPushButton("Forgot password?")
        self._forgot_link.setStyleSheet(
            "QPushButton { background: transparent; border: none; "
            "color: #7C3AED; font-size: 12px; padding: 0; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        self._forgot_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self._forgot_link.clicked.connect(self._show_forgot_password_screen)
        forgot_row.addWidget(self._forgot_link)
        left_layout.addLayout(forgot_row)
        left_layout.addSpacing(4)

        # Error label
        self._error = QLabel("")
        self._error.setStyleSheet("color: #DC2626; font-size: 12px; background: transparent;")
        self._error.setWordWrap(True)
        self._error.hide()
        left_layout.addWidget(self._error)
        left_layout.addSpacing(12)

        # Primary button
        self._submit_btn = QPushButton("Sign in")
        self._submit_btn.setProperty("variant", "primary")
        self._submit_btn.setMinimumHeight(46)
        self._submit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._submit_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 12px; font-size: 15px; font-weight: 600; }"
            "QPushButton:hover { background: #2E2A25; }"
        )
        self._submit_btn.clicked.connect(self._on_submit)
        self._password.returnPressed.connect(self._on_submit)
        self._email.returnPressed.connect(self._on_submit)
        left_layout.addWidget(self._submit_btn)
        left_layout.addSpacing(16)

        # Divider
        divider_row = QHBoxLayout()
        line1 = QFrame()
        line1.setFrameShape(QFrame.Shape.HLine)
        line1.setStyleSheet("color: #E8E2D8; background: transparent;")
        lbl_or = QLabel("or")
        lbl_or.setStyleSheet("color: #7A7268; background: transparent; padding: 0 12px;")
        lbl_or.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line2 = QFrame()
        line2.setFrameShape(QFrame.Shape.HLine)
        line2.setStyleSheet("color: #E8E2D8; background: transparent;")
        divider_row.addWidget(line1, 1)
        divider_row.addWidget(lbl_or)
        divider_row.addWidget(line2, 1)
        left_layout.addLayout(divider_row)
        left_layout.addSpacing(16)

        # Google button — four-color G icon + label
        google_btn = QPushButton("  Continue with Google")
        from PySide6.QtCore import QSize
        google_btn.setIcon(get_google_icon(22))
        google_btn.setIconSize(QSize(22, 22))
        google_btn.setMinimumHeight(44)
        google_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        google_btn.setStyleSheet(
            "QPushButton { background: white; border: 1px solid #E8E2D8; "
            "border-radius: 12px; font-size: 14px; color: #1C1A17; "
            "padding-left: 12px; padding-right: 12px; }"
            "QPushButton:hover { background: #FAF7F0; border: 1px solid #7C3AED; }"
        )
        google_btn.clicked.connect(self._on_google)
        left_layout.addWidget(google_btn)
        left_layout.addSpacing(20)

        # Toggle link — centered under the Google button, zero padding so
        # it sits tight against the ToS footer below (matches signup layout).
        self._toggle_link = QPushButton("Don't have an account? Create one")
        self._toggle_link.setStyleSheet(
            "QPushButton { background: transparent; border: none; "
            "color: #7C3AED; font-size: 13px; text-align: center; padding: 0; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        self._toggle_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_link.clicked.connect(self._toggle_mode)
        left_layout.addWidget(self._toggle_link, alignment=Qt.AlignmentFlag.AlignHCenter)

        left_layout.addStretch(1)

        # ToS/Privacy — centered under the toggle link
        tos = QLabel("By signing up, you agree to our Terms of Service and Privacy Policy.")
        tos.setStyleSheet("color: #7A7268; font-size: 11px; background: transparent;")
        tos.setWordWrap(True)
        tos.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        left_layout.addWidget(tos)

        self._left_stack.addWidget(left)
        layout.addWidget(self._left_stack, 6)

        # ── Right column (hero) ──
        right = QFrame()
        right.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            "stop:0 #1C1A17, stop:1 #2E2A25); border: none;"
        )
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(48, 60, 48, 48)
        right_layout.setSpacing(12)

        hero_text = QLabel("Just speak,\nand get\nthings done.")
        hero_text.setStyleSheet(
            f"font-family: {FONT_SERIF}; font-size: 38px; color: #F5F1EA; "
            "background: transparent; line-height: 1.2;"
        )
        hero_text.setWordWrap(True)
        right_layout.addWidget(hero_text)

        right_layout.addSpacing(24)

        # Hero illustration — animated window mockup with Ruby cursor.
        # Wrapped in a row that left-anchors it to match the headline +
        # subtitle above, rather than floating center-right.
        hero_row = QHBoxLayout()
        hero_row.setContentsMargins(0, 0, 0, 0)
        hero_img = AnimatedAuthHero()
        hero_img.setMinimumHeight(320)
        hero_img.setMinimumWidth(460)
        hero_row.addWidget(hero_img, 1)
        right_layout.addLayout(hero_row, 1)

        hero_sub = QLabel("Ruby watches your screen and guides you through\nany workflow — hands-free.")
        hero_sub.setStyleSheet("color: #B8B0A3; font-size: 14px; background: transparent;")
        hero_sub.setWordWrap(True)
        right_layout.addWidget(hero_sub)

        # Carousel dots placeholder
        dots = QLabel("●  ○  ○  ○")
        dots.setStyleSheet("color: #F5F1EA; font-size: 10px; background: transparent; padding-top: 16px;")
        right_layout.addWidget(dots)

        layout.addWidget(right, 5)
        # Right column: give it a sensible minimum so the hero doesn't squish
        right.setMinimumWidth(460)

    # ── Mode toggle ───────────────────────────────────────────────

    def _toggle_mode(self):
        self._is_signup = not self._is_signup
        self._error.hide()
        if self._is_signup:
            self._headline.setText("Create your account")
            self._submit_btn.setText("Create account")
            self._confirm_pw.show()
            self._forgot_link.hide()
            self._toggle_link.setText("Already have an account? Sign in")
        else:
            self._headline.setText("Let's get you started")
            self._submit_btn.setText("Sign in")
            self._confirm_pw.hide()
            self._forgot_link.show()
            self._toggle_link.setText("Don't have an account? Create one")

    # ── Submit ────────────────────────────────────────────────────

    def _on_submit(self):
        email = self._email.text().strip()
        password = self._password.text()

        if not email or not password:
            self._show_error("Email and password are required.")
            return

        if self._is_signup:
            confirm = self._confirm_pw.text()
            if password != confirm:
                self._show_error("Passwords don't match.")
                return
            if len(password) < 6:
                self._show_error("Password must be at least 6 characters.")
                return

        self._submit_btn.setEnabled(False)
        self._submit_btn.setText("Signing in..." if not self._is_signup else "Creating account...")
        self._error.hide()
        self._pending_email = email  # remembered for the OTP screen

        if self._is_signup:
            self._worker = _SignupWorker(self._auth.sign_up_email, email, password)
            self._worker.finished.connect(self._on_signup_result)
        else:
            self._worker = _AuthWorker(self._auth.sign_in_email, email, password)
            self._worker.finished.connect(self._on_auth_result)
        self._worker.start()

    def _on_google(self):
        self._submit_btn.setEnabled(False)
        self._error.hide()
        self._worker = _AuthWorker(self._auth.sign_in_oauth, "google")
        self._worker.finished.connect(self._on_auth_result)
        self._worker.start()

    def _on_auth_result(self, ok: bool, error: str):
        self._submit_btn.setEnabled(True)
        self._submit_btn.setText("Create account" if self._is_signup else "Sign in")
        if ok:
            self.signed_in.emit(self._auth.user or {})
            return
        # If the backend says the account exists but isn't verified yet,
        # send the user into the OTP screen instead of showing a dead-end error.
        reason = getattr(self._auth, "last_signin_reason", "") or ""
        if reason == "unverified" and getattr(self, "_pending_email", ""):
            self._show_otp_screen(self._pending_email)
            return
        self._show_error(error or "Authentication failed.")

    def _on_signup_result(self, ok: bool, error: str, needs_verification: bool):
        self._submit_btn.setEnabled(True)
        self._submit_btn.setText("Create account")
        if ok:
            # Email confirmation disabled on the Supabase project — already signed in
            self.signed_in.emit(self._auth.user or {})
            return
        if needs_verification:
            self._show_otp_screen(self._pending_email)
            return
        self._show_error(error or "Sign up failed.")

    def _show_otp_screen(self, email: str):
        """Swap the left column to the OTP entry screen."""
        otp = OtpScreen(self._auth, email)
        otp.verified.connect(self._on_otp_verified)
        otp.back.connect(self._on_otp_back)
        # If there's an old OTP screen already stacked, remove it first
        while self._left_stack.count() > 1:
            w = self._left_stack.widget(1)
            self._left_stack.removeWidget(w)
            w.deleteLater()
        self._left_stack.addWidget(otp)
        self._left_stack.setCurrentIndex(1)

    def _on_otp_verified(self, user: dict):
        self.signed_in.emit(user or self._auth.user or {})

    def _on_otp_back(self):
        self._left_stack.setCurrentIndex(0)

    def _show_forgot_password_screen(self):
        """Swap the left column to the forgot-password flow."""
        scr = ForgotPasswordScreen(self._auth)
        scr.reset_done.connect(self._on_reset_done)
        scr.back.connect(self._on_forgot_back)
        while self._left_stack.count() > 1:
            w = self._left_stack.widget(1)
            self._left_stack.removeWidget(w)
            w.deleteLater()
        self._left_stack.addWidget(scr)
        self._left_stack.setCurrentIndex(1)

    def _on_reset_done(self, user: dict):
        self.signed_in.emit(user or self._auth.user or {})

    def _on_forgot_back(self):
        self._left_stack.setCurrentIndex(0)

    def _show_error(self, msg: str):
        self._error.setText(msg)
        self._error.show()
