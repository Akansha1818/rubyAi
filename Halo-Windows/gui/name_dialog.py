"""Name / rename dialog — typed input OR voice dictation.

Reused in three places:
  1. + Record new routine button (initial empty)
  2. Rename button on a routine card (prefilled)
  3. Post-recording "should I rename this?" prompt (prefilled)
"""

from PySide6.QtCore import Qt, QObject, Signal, QTimer
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QWidget,
)


class _DictationBridge(QObject):
    """Thin QObject so a background-thread voice callback can marshal back
    onto the Qt main thread via a signal."""
    transcript = Signal(str)


class NameDialog(QDialog):
    def __init__(self, parent=None, title="Name this routine", initial: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(420)
        self.result_name = ""
        self._bridge = _DictationBridge()
        self._bridge.transcript.connect(self._on_dictation_result)
        self._dictating = False
        self._build_ui(title, initial)

    def _build_ui(self, title: str, initial: str):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(16)

        heading = QLabel(title)
        heading.setProperty("role", "h1")
        layout.addWidget(heading)

        hint = QLabel("Type a name or click the mic to dictate.")
        hint.setProperty("role", "muted")
        layout.addWidget(hint)

        # Input row with mic button
        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        self._input = QLineEdit()
        self._input.setText(initial)
        self._input.setPlaceholderText("e.g. draft report")
        self._input.setMinimumHeight(42)
        self._input.selectAll()
        input_row.addWidget(self._input, 1)

        self._mic_btn = QPushButton("🎙")
        self._mic_btn.setFixedSize(42, 42)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setToolTip("Dictate a name")
        self._mic_btn.clicked.connect(self._toggle_dictation)
        input_row.addWidget(self._mic_btn)

        layout.addLayout(input_row)

        # Error label (hidden unless we have one)
        self._error = QLabel("")
        self._error.setStyleSheet("color: #DC2626; font-size: 12px;")
        self._error.hide()
        layout.addWidget(self._error)

        # Action row
        layout.addSpacing(8)
        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("OK")
        ok_btn.setProperty("variant", "primary")
        ok_btn.clicked.connect(self._accept)
        ok_btn.setDefault(True)
        actions.addWidget(cancel_btn)
        actions.addWidget(ok_btn)
        layout.addLayout(actions)

    # ── Dictation ─────────────────────────────────────────────────

    def _toggle_dictation(self):
        try:
            from voice_input import VoiceInputManager
        except ImportError:
            return

        if self._dictating:
            VoiceInputManager.clear_dictation_callback()
            self._set_dictating(False)
            return

        # Route the next utterance into our signal (thread-safe)
        def _cb(text: str):
            self._bridge.transcript.emit(text)

        VoiceInputManager.set_dictation_callback(_cb)
        self._set_dictating(True)

        # Safety — auto-clear after 12s if no utterance arrives
        QTimer.singleShot(12000, self._dictation_timeout)

    def _set_dictating(self, on: bool):
        self._dictating = on
        if on:
            self._mic_btn.setText("…")
            self._input.setPlaceholderText("Listening — speak now")
        else:
            self._mic_btn.setText("🎙")
            self._input.setPlaceholderText("e.g. draft report")

    def _dictation_timeout(self):
        if not self._dictating:
            return
        try:
            from voice_input import VoiceInputManager
            VoiceInputManager.clear_dictation_callback()
        except ImportError:
            pass
        self._set_dictating(False)

    def _on_dictation_result(self, text: str):
        self._set_dictating(False)
        if text:
            # Strip trailing punctuation and common filler words Whisper adds
            cleaned = text.strip().rstrip(".,!?")
            self._input.setText(cleaned)
            self._input.setFocus()
            self._input.selectAll()

    # ── Validation & accept ───────────────────────────────────────

    def _accept(self):
        name = self._input.text().strip()
        if not name:
            self._show_error("Name can't be empty.")
            return
        if len(name) > 60:
            self._show_error("Name is too long (max 60 characters).")
            return
        self.result_name = name
        self.accept()

    def _show_error(self, msg: str):
        self._error.setText(msg)
        self._error.show()

    def closeEvent(self, ev):
        # Make sure we don't leave the voice dictation callback dangling
        try:
            from voice_input import VoiceInputManager
            VoiceInputManager.clear_dictation_callback()
        except ImportError:
            pass
        super().closeEvent(ev)
