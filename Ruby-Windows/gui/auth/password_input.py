"""Password field with a show/hide eye toggle on the right edge."""

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import QLineEdit, QPushButton

from gui.assets import get_eye_icon


class PasswordInput(QLineEdit):
    """QLineEdit subclass with a built-in eye-toggle button overlayed on
    the right edge. Click flips echoMode between Password and Normal and
    swaps the icon between eye-open and eye-off."""

    def __init__(self, placeholder: str = "Password", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setEchoMode(QLineEdit.EchoMode.Password)
        self.setMinimumHeight(44)

        self._visible = False
        self._toggle = QPushButton(self)
        self._toggle.setIcon(get_eye_icon(open=False, size=20))
        self._toggle.setIconSize(QSize(20, 20))
        self._toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle.setFlat(True)
        self._toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._toggle.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0; }"
            "QPushButton:hover { background: rgba(0,0,0,0.04); border-radius: 4px; }"
        )
        self._toggle.clicked.connect(self._flip)

        # Reserve space on the right so text doesn't slide under the button
        self.setTextMargins(0, 0, 32, 0)

    def _flip(self):
        self._visible = not self._visible
        self.setEchoMode(
            QLineEdit.EchoMode.Normal if self._visible
            else QLineEdit.EchoMode.Password
        )
        self._toggle.setIcon(get_eye_icon(open=self._visible, size=20))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Position the toggle inside the right edge, vertically centered
        btn_size = 28
        x = self.width() - btn_size - 6
        y = (self.height() - btn_size) // 2
        self._toggle.setGeometry(x, y, btn_size, btn_size)
