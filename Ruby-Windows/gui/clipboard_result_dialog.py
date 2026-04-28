
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QClipboard
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextEdit,
    QApplication, QSizePolicy,
)

class ClipboardResultDialog(QWidget):

    _instance: "ClipboardResultDialog | None" = None

    @classmethod
    def show_result(cls, action_label: str, action_arg: str, result_text: str):
        if cls._instance is None or not cls._instance.isVisible():
            cls._instance = ClipboardResultDialog()
        cls._instance.set_content(action_label, action_arg, result_text)
        cls._instance.show()
        cls._instance.raise_()
        cls._instance.activateWindow()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ruby — Clipboard result")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumSize(520, 360)
        self.resize(620, 420)
        self.setStyleSheet(
            "QWidget { background: #F6F2EC; color: #1C1A17; }"
            "QLabel { background: transparent; }"
            "QTextEdit { background: #FFFFFF; border: 1px solid #E0DBD3; "
            "border-radius: 10px; padding: 14px; font-size: 14px; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)

        self._heading = QLabel("Clipboard result")
        self._heading.setStyleSheet(
            "font-family: Georgia, 'DM Serif Display', serif; "
            "font-size: 22px; font-weight: 600;"
        )
        layout.addWidget(self._heading)

        self._sub = QLabel("")
        self._sub.setStyleSheet("color: #7A7268; font-size: 13px;")
        self._sub.setWordWrap(True)
        layout.addWidget(self._sub)

        self._body = QTextEdit()
        self._body.setReadOnly(True)
        self._body.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        body_font = QFont()
        body_font.setFamily("Inter")
        body_font.setPointSize(11)
        self._body.setFont(body_font)
        layout.addWidget(self._body, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)

        self._copied_note = QLabel("Copied to your clipboard.")
        self._copied_note.setStyleSheet(
            "color: #16A34A; font-size: 12px; padding: 0 4px;"
        )
        footer.addWidget(self._copied_note)
        footer.addStretch(1)

        copy_btn = QPushButton("Copy again")
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.setMinimumHeight(36)
        copy_btn.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid #E0DBD3; "
            "color: #1C1A17; border-radius: 10px; padding: 6px 18px; font-size: 13px; }"
            "QPushButton:hover { border-color: #7C3AED; color: #7C3AED; }"
        )
        copy_btn.clicked.connect(self._copy)
        footer.addWidget(copy_btn)

        close_btn = QPushButton("Close")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setMinimumHeight(36)
        close_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 10px; padding: 6px 22px; font-size: 13px; font-weight: 600; }"
            "QPushButton:hover { background: #2E2A25; }"
        )
        close_btn.clicked.connect(self.close)
        footer.addWidget(close_btn)

        layout.addLayout(footer)

    def set_content(self, action_label: str, action_arg: str, result_text: str):
        label = (action_label or "Clipboard result").strip()
        arg = (action_arg or "").strip()
        self._heading.setText(label if not arg else f"{label} — {arg}")
        self._sub.setText(
            "Ruby processed your clipboard text. The full result is below "
            "and has been copied back to your clipboard so you can paste it."
        )
        self._body.setPlainText(result_text or "")

    def _copy(self):
        text = self._body.toPlainText()
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text, mode=QClipboard.Mode.Clipboard)
            self._copied_note.setText("Copied to your clipboard.")
            self._copied_note.setStyleSheet(
                "color: #16A34A; font-size: 12px; padding: 0 4px;"
            )
