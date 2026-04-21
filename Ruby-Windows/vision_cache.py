"""Vision description cache for browser hybrid-mode steps.

Keyed on (url, step_text) → description. Lets Ruby skip the ~700ms
vision call when the user replays a flow on the same page. Cache
persists across launches in %APPDATA%\\Ruby\\vision_cache.json.
"""

import json
import os
import sys
import threading
from urllib.parse import urlparse


def _cache_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
    return os.path.join(base, "Ruby", "vision_cache.json")


def _url_key(url: str) -> str:
    """Normalize URL to a stable cache key — domain + path, no query/fragment.
    Same page with different ?utm_ or #fragment hits the same cache bucket."""
    if not url:
        return ""
    try:
        p = urlparse(url)
        host = (p.netloc or "").lower().lstrip("www.")
        path = (p.path or "/").rstrip("/")
        if not path:
            path = "/"
        return f"{host}{path}"
    except Exception:
        return url[:200]


class VisionCache:
    """Thread-safe, disk-backed cache of vision descriptions."""

    def __init__(self):
        self._path = _cache_path()
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, str]] = {}  # url_key -> { step_text -> description }
        self._load()

    def _load(self):
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                with self._lock:
                    self._data = loaded
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with self._lock:
                snapshot = dict(self._data)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(snapshot, f)
        except OSError:
            pass

    def get(self, url: str, step_text: str) -> str:
        """Return cached description or empty string if not found."""
        key = _url_key(url)
        if not key:
            return ""
        with self._lock:
            return self._data.get(key, {}).get(step_text.strip(), "")

    def set(self, url: str, step_text: str, description: str):
        if not description:
            return
        key = _url_key(url)
        if not key:
            return
        step_k = step_text.strip()
        if not step_k:
            return
        with self._lock:
            self._data.setdefault(key, {})[step_k] = description[:200]
        # Fire-and-forget disk save — lazy so repeat writes don't thrash I/O
        threading.Thread(target=self._save, daemon=True).start()


# Module-level singleton
vision_cache = VisionCache()
