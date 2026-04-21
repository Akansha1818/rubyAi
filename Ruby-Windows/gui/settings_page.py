"""Settings page — embedded in the main window's Settings tab.

Three cards: Voice / Guidance / Appearance. Each control reads from
settings.py on mount and writes on change. Changes apply live across
all subsystems via the settings._Settings._fire() callback chain."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QComboBox,
    QCheckBox, QPushButton, QFrame, QScrollArea, QButtonGroup, QRadioButton,
)

from settings import settings, DEFAULTS


class _Card(QFrame):
    """Visual container matching the 'card' aesthetic of the rest of the app."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingsCard")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(28, 24, 28, 24)
        self._layout.setSpacing(14)

        heading = QLabel(title)
        heading.setProperty("role", "h1")
        self._layout.addWidget(heading)

    def add_row(self, label_text: str, control: QWidget):
        row = QHBoxLayout()
        row.setSpacing(16)
        lbl = QLabel(label_text)
        lbl.setMinimumWidth(200)
        row.addWidget(lbl)
        row.addWidget(control, 1)
        self._layout.addLayout(row)


class _SliderRow(QWidget):
    """Slider + live-updating value readout."""
    value_changed = Signal(int)

    def __init__(self, minimum: int, maximum: int, value: int, suffix: str = ""):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setMinimum(minimum)
        self._slider.setMaximum(maximum)
        self._slider.setValue(value)

        self._label = QLabel(f"{value}{suffix}")
        self._label.setMinimumWidth(60)
        self._label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._suffix = suffix

        self._slider.valueChanged.connect(self._on_changed)

        layout.addWidget(self._slider, 1)
        layout.addWidget(self._label)

    def _on_changed(self, v: int):
        self._label.setText(f"{v}{self._suffix}")
        self.value_changed.emit(v)


class SettingsPage(QScrollArea):
    """The main Settings tab content — not a dialog, lives inside the window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(48, 32, 48, 32)
        outer.setSpacing(20)

        heading = QLabel("Settings")
        heading.setProperty("role", "hero")
        outer.addWidget(heading)

        sub = QLabel("Tune Ruby to your mic, apps, and taste. Changes apply instantly.")
        sub.setProperty("role", "muted")
        outer.addWidget(sub)

        outer.addSpacing(8)

        # ── Voice card ───────────────────────────────────────────────
        voice = _Card("Voice")
        mic_normal = _SliderRow(200, 1500, settings.get("mic_threshold_normal"))
        mic_normal.value_changed.connect(
            lambda v: settings.set("mic_threshold_normal", v)
        )
        voice.add_row("Microphone sensitivity", mic_normal)

        mic_excl = _SliderRow(800, 3000, settings.get("mic_threshold_exclusive"))
        mic_excl.value_changed.connect(
            lambda v: settings.set("mic_threshold_exclusive", v)
        )
        voice.add_row("Recording sensitivity", mic_excl)

        tts_voice = QComboBox()
        tts_voice.addItems([
            "en-US-AriaNeural",
            "en-US-JennyNeural",
            "en-US-GuyNeural",
            "en-GB-SoniaNeural",
            "en-GB-RyanNeural",
            "en-AU-NatashaNeural",
        ])
        current_voice = settings.get("tts_voice")
        idx = tts_voice.findText(current_voice)
        if idx >= 0:
            tts_voice.setCurrentIndex(idx)
        tts_voice.currentTextChanged.connect(
            lambda v: settings.set("tts_voice", v)
        )
        voice.add_row("TTS voice", tts_voice)

        tts_rate = _SliderRow(-50, 50, settings.get("tts_rate"), suffix="%")
        tts_rate.value_changed.connect(lambda v: settings.set("tts_rate", v))
        voice.add_row("TTS speed", tts_rate)

        outer.addWidget(voice)

        # ── Guidance card ─────────────────────────────────────────────
        guide = _Card("Guidance")
        radius = _SliderRow(40, 200, settings.get("click_radius"), suffix=" px")
        radius.value_changed.connect(lambda v: settings.set("click_radius", v))
        guide.add_row("Click radius", radius)

        # text_input_advance is stored as float seconds; use int slider 10..40 / 10
        ta = _SliderRow(10, 40, int(settings.get("text_input_advance_sec") * 10))
        ta.value_changed.connect(
            lambda v: settings.set("text_input_advance_sec", v / 10.0)
        )
        guide.add_row("Text-input advance (tenths of a second)", ta)

        vision_tog = QCheckBox("Enabled")
        vision_tog.setChecked(settings.get("vision_fallback_enabled"))
        vision_tog.stateChanged.connect(
            lambda s: settings.set("vision_fallback_enabled", bool(s))
        )
        guide.add_row("Vision fallback", vision_tog)

        browser_tog = QCheckBox("Enabled")
        browser_tog.setChecked(settings.get("browser_context_enabled"))
        browser_tog.stateChanged.connect(
            lambda s: settings.set("browser_context_enabled", bool(s))
        )
        guide.add_row("Browser page context", browser_tog)

        outer.addWidget(guide)

        # ── Appearance card ──────────────────────────────────────────
        appearance = _Card("Appearance")
        theme_row = QHBoxLayout()
        light = QRadioButton("Light")
        dark = QRadioButton("Dark")
        group = QButtonGroup(self)
        group.addButton(light, 0)
        group.addButton(dark, 1)
        if settings.get("theme") == "dark":
            dark.setChecked(True)
        else:
            light.setChecked(True)
        light.toggled.connect(lambda v: v and settings.set("theme", "light"))
        dark.toggled.connect(lambda v: v and settings.set("theme", "dark"))
        theme_container = QWidget()
        theme_container.setLayout(theme_row)
        theme_row.addWidget(light)
        theme_row.addWidget(dark)
        theme_row.addStretch(1)
        appearance.add_row("Theme", theme_container)

        outer.addWidget(appearance)

        # ── Footer ───────────────────────────────────────────────────
        outer.addSpacing(12)
        footer = QHBoxLayout()
        footer.addStretch(1)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset)
        save_btn = QPushButton("Save")
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(lambda: settings.save())
        footer.addWidget(reset)
        footer.addWidget(save_btn)
        outer.addLayout(footer)

        outer.addStretch(1)
        self.setWidget(container)

    def _reset(self):
        settings.reset_to_defaults()
        settings.save()
        # Re-render by reconstructing — simplest approach
        parent = self.parentWidget()
        if parent is not None:
            # Let the main window refresh this tab
            pass
