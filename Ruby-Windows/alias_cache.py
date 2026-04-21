"""Dynamic alias cache for UI target label variants.

Caches LLM-generated alias lists keyed on (app_name, target). Disk-persists
to %APPDATA%\\Ruby\\alias_cache.json (cross-platform via sys.platform).
"""

import json
import os
import sys
import threading


def _cache_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
    return os.path.join(base, "Ruby", "alias_cache.json")


class AliasCache:
    def __init__(self):
        self._path = _cache_path()
        self._lock = threading.Lock()
        self._data: dict[str, list[str]] = {}
        self._load()

    def _key(self, app: str, target: str) -> str:
        return f"{(app or '').lower()}::{(target or '').lower().strip()}"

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
                snap = dict(self._data)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(snap, f)
        except OSError:
            pass

    def get(self, app: str, target: str) -> list:
        k = self._key(app, target)
        with self._lock:
            entry = self._data.get(k)
        return list(entry) if isinstance(entry, list) else []

    def set(self, app: str, target: str, aliases: list):
        if not aliases:
            return
        k = self._key(app, target)
        with self._lock:
            self._data[k] = list(aliases)
        threading.Thread(target=self._save, daemon=True).start()


alias_cache = AliasCache()
