"""Ruby user settings — persisted to %APPDATA%\\Ruby\\settings.json.

Single source of truth for all runtime-tunable knobs (mic sensitivity,
TTS voice, click radius, vision toggle, theme, etc.). Subsystems read
from here on each loop iteration so changes apply live without restart.

Usage:
    from settings import settings
    threshold = settings.get("mic_threshold_normal", 450)

    settings.set("click_radius", 120)      # fires listeners
    settings.save()                        # persists to disk
"""

import json
import os
import sys
import threading
from typing import Any


DEFAULTS: dict[str, Any] = {
    # Voice
    "mic_threshold_normal": 450,
    "mic_threshold_exclusive": 1800,
    "tts_voice": "en-US-AriaNeural",
    "tts_rate": 30,  # percentage offset, -50..+50 (matches old hardcoded +30%)

    # Guidance
    "click_radius": 80,
    "text_input_advance_sec": 2.0,
    "vision_fallback_enabled": True,
    "browser_context_enabled": True,

    # Appearance
    "theme": "light",  # "light" | "dark"

    # Flags / state
    "browser_ext_nudged": False,
    "browser_ext_reminder_suppressed": False,
}


def _get_settings_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get(
            "XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config")
        )
    return os.path.join(base, "Ruby", "settings.json")


class _Settings:
    def __init__(self):
        self._path = _get_settings_path()
        self._lock = threading.Lock()
        self._data: dict[str, Any] = dict(DEFAULTS)
        self._listeners: list = []
        self.load()

    def load(self) -> None:
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                # Merge onto defaults so new keys pick up new defaults
                with self._lock:
                    self._data = {**DEFAULTS, **loaded}
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with self._lock:
                snapshot = dict(self._data)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=2)
        except OSError as e:
            print(f"[settings] save failed: {e}", flush=True)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            if key in self._data:
                return self._data[key]
        return DEFAULTS.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value
        self._fire(key, value)

    def update(self, **kwargs: Any) -> None:
        with self._lock:
            self._data.update(kwargs)
        for k, v in kwargs.items():
            self._fire(k, v)

    def reset_to_defaults(self) -> None:
        with self._lock:
            self._data = dict(DEFAULTS)
        for k, v in DEFAULTS.items():
            self._fire(k, v)

    def on_change(self, callback) -> None:
        """Register a callback(key, value) that fires on any setting change."""
        self._listeners.append(callback)

    def _fire(self, key: str, value: Any) -> None:
        for cb in list(self._listeners):
            try:
                cb(key, value)
            except Exception as e:
                print(f"[settings] listener error: {e}", flush=True)


settings = _Settings()
