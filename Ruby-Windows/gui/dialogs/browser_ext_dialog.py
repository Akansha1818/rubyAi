
import webbrowser

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
)

EXTENSION_URLS = {
    "chrome":  "https://chromewebstore.google.com/",
    "edge":    "https://microsoftedge.microsoft.com/addons/",
    "firefox": "https://addons.mozilla.org/",
    "safari":  None,
}

def open_store(browser_kind: str):
    url = EXTENSION_URLS.get(browser_kind)
    if url:
        webbrowser.open(url)

class BrowserExtensionDialog(QDialog):

    def __init__(self, parent=None, detected_browser: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Ruby browser extension")
        self.setModal(True)
        self.setMinimumWidth(440)
        self._build_ui(detected_browser or "")

    def _build_ui(self, detected: str):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 32, 36, 28)
        layout.setSpacing(14)

        title = QLabel("🧩  One more thing")
        title.setProperty("role", "hero")
        layout.addWidget(title)

        body = QLabel(
            "To read the current web page, Ruby needs the Ruby browser "
            "extension installed. It's quick — one click to install, and "
            "Ruby will automatically pick up where you left off."
        )
        body.setProperty("role", "muted")
        body.setWordWrap(True)
        layout.addWidget(body)

        layout.addSpacing(8)

        name_to_kind = {
            "Google Chrome": "chrome", "Chromium": "chrome", "Brave": "chrome", "Arc": "chrome",
            "Microsoft Edge": "edge",
            "Firefox": "firefox", "Mozilla Firefox": "firefox",
            "Safari": "safari",
        }
        highlight = name_to_kind.get(detected, "")

        for kind, label in (("chrome", "Install for Chrome"),
                             ("edge",   "Install for Edge"),
                             ("firefox","Install for Firefox")):
            btn = QPushButton(f"{label}  ↗")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if kind == highlight:
                btn.setProperty("variant", "primary")
            btn.clicked.connect(lambda _, k=kind: open_store(k))
            layout.addWidget(btn)

        if highlight == "safari" or detected == "Safari":
            safari_note = QLabel("Safari support is coming in a future update.")
            safari_note.setProperty("role", "muted")
            safari_note.setStyleSheet("font-size: 12px; padding-top: 6px;")
            layout.addWidget(safari_note)

        already = QLabel(
            "Already installed? Make sure it's enabled on this tab, then try again."
        )
        already.setProperty("role", "muted")
        already.setStyleSheet("font-size: 12px; padding-top: 6px;")
        already.setWordWrap(True)
        layout.addWidget(already)

        layout.addSpacing(8)

        row = QHBoxLayout()
        row.addStretch(1)
        dismiss = QPushButton("Dismiss")
        dismiss.clicked.connect(self.reject)
        row.addWidget(dismiss)
        retry = QPushButton("I've installed it — try now")
        retry.setProperty("variant", "primary")
        retry.clicked.connect(self._check_and_close)
        row.addWidget(retry)
        layout.addLayout(row)

    def _check_and_close(self):
        try:
            from browser_bridge import is_extension_alive
            if is_extension_alive():
                self.accept()
                return
        except ImportError:
            pass
        self.reject()
