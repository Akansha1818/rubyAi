"""Learn tab — paste a video URL to train Ruby from a tutorial.

Two paths to trigger video learning:
  1. Voice: say "Ruby, watch this video and save as X" with a URL in clipboard
  2. GUI:   open this tab, paste the URL, type a routine name, click Learn

Both go through the same `video_learner.learn_from_source(...)` pipeline.
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QFrame, QScrollArea,
)

from gui.theme import FONT_SERIF
from gui.signals import get_bus


class LearnTab(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._learning_name: str | None = None
        get_bus().routines_changed.connect(self._on_routines_changed)

        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(40, 32, 40, 32)
        outer.setSpacing(20)

        # Hero headline
        hero = QLabel("Learn from a tutorial video")
        hero.setStyleSheet(f"font-family: {FONT_SERIF}; font-size: 30px; color: #1C1A17;")
        hero.setWordWrap(True)
        outer.addWidget(hero)

        sub = QLabel(
            "Paste a YouTube link or a local video path. Ruby will download it, "
            "transcribe the narration, and save the steps as a routine you can "
            "replay by voice."
        )
        sub.setStyleSheet("font-family: 'Inter'; font-size: 14px; color: #7A7268;")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        outer.addSpacing(12)

        # Main card
        card = QFrame()
        card.setObjectName("LearnCard")
        card.setStyleSheet(
            "QFrame#LearnCard { background: white; border: 1px solid #E0DBD3; "
            "border-radius: 16px; }"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(28, 24, 28, 24)
        cl.setSpacing(14)

        # Routine name
        name_lbl = QLabel("Routine name")
        name_lbl.setStyleSheet("font-family: 'Inter'; font-size: 13px; font-weight: 500; color: #1C1A17;")
        cl.addWidget(name_lbl)
        self._name_input = QLineEdit()
        self._name_input.setPlaceholderText("e.g. change keyboard shortcuts")
        self._name_input.setMinimumHeight(40)
        cl.addWidget(self._name_input)

        cl.addSpacing(6)

        # URL field
        url_lbl = QLabel("Video URL or local path")
        url_lbl.setStyleSheet("font-family: 'Inter'; font-size: 13px; font-weight: 500; color: #1C1A17;")
        cl.addWidget(url_lbl)
        url_row = QHBoxLayout()
        url_row.setSpacing(8)
        self._url_input = QLineEdit()
        self._url_input.setPlaceholderText("https://youtube.com/watch?v=... or C:\\path\\to\\video.mp4")
        self._url_input.setMinimumHeight(40)
        paste_btn = QPushButton("Paste")
        paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        paste_btn.setMinimumHeight(40)
        paste_btn.clicked.connect(self._paste_from_clipboard)
        url_row.addWidget(self._url_input, 1)
        url_row.addWidget(paste_btn)
        cl.addLayout(url_row)

        cl.addSpacing(8)

        # Status / error label
        self._status = QLabel("")
        self._status.setStyleSheet("font-family: 'Inter'; font-size: 12px; color: #7A7268;")
        self._status.setWordWrap(True)
        self._status.hide()
        cl.addWidget(self._status)

        # Learn button
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self._learn_btn = QPushButton("Start learning")
        self._learn_btn.setProperty("variant", "primary")
        self._learn_btn.setMinimumHeight(44)
        self._learn_btn.setMinimumWidth(160)
        self._learn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._learn_btn.setStyleSheet(
            "QPushButton { background: #1C1A17; color: white; border: none; "
            "border-radius: 12px; padding: 10px 22px; font-size: 14px; font-weight: 600; }"
            "QPushButton:hover { background: #2E2A25; }"
            "QPushButton:disabled { background: #A8A29A; }"
        )
        self._learn_btn.clicked.connect(self._start_learning)
        btn_row.addWidget(self._learn_btn)
        cl.addLayout(btn_row)

        outer.addWidget(card)

        # Info card
        tips = QFrame()
        tips.setObjectName("TipsCard")
        tips.setStyleSheet(
            "QFrame#TipsCard { background: #F3EEFF; border: 1px solid #DDD0FF; "
            "border-radius: 14px; }"
        )
        tl = QVBoxLayout(tips)
        tl.setContentsMargins(20, 16, 20, 16)
        tl.setSpacing(6)
        tip_title = QLabel("💡 Tips")
        tip_title.setStyleSheet("font-family: 'Inter'; font-size: 13px; font-weight: 600; color: #5B21B6;")
        tl.addWidget(tip_title)
        for line in (
            "Ruby learns from the narrator's voice — silent tutorials won't work.",
            "Shorter clips (under 15 minutes) learn faster.",
            "You can also trigger this from voice: copy a URL, then say \"Ruby, watch this video and save as my-routine\".",
        ):
            row = QLabel(f"•  {line}")
            row.setStyleSheet("font-family: 'Inter'; font-size: 12px; color: #5B21B6;")
            row.setWordWrap(True)
            tl.addWidget(row)
        outer.addWidget(tips)

        outer.addStretch(1)
        self.setWidget(container)

    # ── Handlers ──────────────────────────────────────────────────

    def _paste_from_clipboard(self):
        from PySide6.QtWidgets import QApplication
        cb = QApplication.clipboard()
        text = cb.text().strip() if cb else ""
        if text:
            self._url_input.setText(text)

    def _start_learning(self):
        name = self._name_input.text().strip()
        url = self._url_input.text().strip()
        if not name:
            self._show_status("Give the routine a name first.", error=True)
            return
        if not url:
            self._show_status("Paste a video URL or file path.", error=True)
            return

        from gui.main_window import get_app_module
        app = get_app_module()
        if app is None:
            self._show_status("Ruby isn't fully initialized yet.", error=True)
            return

        # Kick off the learn in a background thread
        import threading
        threading.Thread(
            target=app.start_video_learning_with_url,
            args=(name, url),
            daemon=True,
        ).start()

        self._learning_name = name
        self._show_status(
            f"Learning '{name}' — this may take a minute. I'll tell you when I'm done.",
            error=False,
        )
        self._learn_btn.setEnabled(False)
        # Re-enable after 60s so user can try again if needed
        QTimer.singleShot(60000, lambda: self._learn_btn.setEnabled(True))

    def _on_routines_changed(self):
        name = self._learning_name
        if not name:
            return
        # Confirm the routine actually landed in memory before swapping the message
        try:
            from gui.main_window import get_app_module
            app = get_app_module()
            if app is None or getattr(app, "memory", None) is None:
                return
            if not app.memory.get_routine(name):
                return
        except Exception:
            return
        self._show_status(
            f"Routine '{name}' saved. You can say \"Ruby, do my {name}\" to replay it.",
            error=False,
        )
        self._learn_btn.setEnabled(True)
        self._name_input.clear()
        self._url_input.clear()
        self._learning_name = None

    def _show_status(self, msg: str, error: bool = False):
        self._status.setText(msg)
        color = "#DC2626" if error else "#16A34A"
        self._status.setStyleSheet(f"font-family: 'Inter'; font-size: 12px; color: {color};")
        self._status.show()
