"""Plan cache — stores Tavily-improved plans so repeat tasks are instant.

Key: (app_name, normalized task phrase)
Value: {steps: list[str], target_elements: list[str], updated_at: float}

Persists to %APPDATA%\\Halo\\plan_cache.json (cross-platform via sys.platform branch).
"""

import json
import os
import sys
import threading
import time


def _cache_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
    return os.path.join(base, "Halo", "plan_cache.json")


def _normalize_task(task: str) -> str:
    """Normalize so 'change profile visibility' and 'Change Profile Visibility!'
    hit the same cache row."""
    import re as _re
    t = (task or "").lower().strip()
    t = _re.sub(r"[^a-z0-9 ]+", "", t)
    t = _re.sub(r"\s+", " ", t).strip()
    return t


class PlanCache:
    """Thread-safe, disk-backed. Entries live for 30 days — after that we
    refresh because app UIs change."""

    MAX_AGE_SEC = 30 * 24 * 3600

    def __init__(self):
        self._path = _cache_path()
        self._lock = threading.Lock()
        self._data: dict = {}  # key -> {steps, target_elements, updated_at}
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
                snap = dict(self._data)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(snap, f)
        except OSError:
            pass

    def _key(self, app_name: str, task: str) -> str:
        return f"{(app_name or '').lower()}::{_normalize_task(task)}"

    def get(self, app_name: str, task: str) -> "dict | None":
        key = self._key(app_name, task)
        with self._lock:
            entry = self._data.get(key)
        if not entry:
            return None
        # TTL check
        if time.time() - float(entry.get("updated_at", 0)) > self.MAX_AGE_SEC:
            return None
        steps = entry.get("steps") or []
        targets = entry.get("target_elements") or []
        if not steps:
            return None
        return {"steps": list(steps), "target_elements": list(targets)}

    def set(self, app_name: str, task: str, steps: list, targets: list):
        key = self._key(app_name, task)
        with self._lock:
            self._data[key] = {
                "steps": list(steps),
                "target_elements": list(targets),
                "updated_at": time.time(),
            }
        threading.Thread(target=self._save, daemon=True).start()


plan_cache = PlanCache()
