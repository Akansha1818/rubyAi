"""Agent 4 — Memory: Session learning, knowledge base, self-improvement."""

import os
import sys
import json
import time
import threading
from typing import Optional


def _get_kb_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
    return os.path.join(base, "Halo", "knowledge_base.json")


def _get_resolution() -> str:
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        w = ctypes.windll.user32.GetSystemMetrics(0)
        h = ctypes.windll.user32.GetSystemMetrics(1)
        return f"{w}x{h}"
    except Exception:
        return "unknown"


class MemoryStore:
    """Local knowledge base — learns element positions and task patterns over time."""

    def __init__(self):
        self._path = _get_kb_path()
        self._lock = threading.Lock()
        self._kb = self._load()
        self._session_log = []  # Raw events from current session
        self._resolution = _get_resolution()
        print(f"[memory] Knowledge base: {self._path}", flush=True)
        stats = self._get_stats()
        if stats["elements"] > 0:
            print(f"[memory] {stats['elements']} elements learned across {stats['apps']} apps", flush=True)

    def _load(self) -> dict:
        try:
            if os.path.exists(self._path):
                with open(self._path, "r") as f:
                    return json.load(f)
        except Exception as e:
            print(f"[memory] Load error: {e}", flush=True)
        return {
            "apps": {},
            "routines": {},
            "learned_vocabulary": {},  # word -> count
            "global_patterns": {"last_distilled": None},
        }

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(self._path, "w") as f:
                json.dump(self._kb, f, indent=2)
        except Exception as e:
            print(f"[memory] Save error: {e}", flush=True)

    def _get_stats(self) -> dict:
        apps = len(self._kb.get("apps", {}))
        elements = sum(
            len(app_data.get("elements", {}))
            for app_data in self._kb.get("apps", {}).values()
        )
        return {"apps": apps, "elements": elements}

    # ── Short-term session state ──────────────────────────────────────

    def log_event(self, event_type: str, data: dict):
        """Log a raw event from the current session."""
        self._session_log.append({
            "type": event_type,
            "time": time.time(),
            "resolution": self._resolution,
            **data,
        })

    def clear_session(self):
        self._session_log = []

    # ── Knowledge Base Consultation ───────────────────────────────────

    def get_element_confidence(self, app_name: str, element_label: str) -> float:
        """Get confidence score (0-1) for a known element."""
        with self._lock:
            app = self._kb.get("apps", {}).get(app_name, {})
            el = app.get("elements", {}).get(element_label, {})
            if not el:
                return 0.0
            total = el.get("total_attempts", 0)
            if total == 0:
                return 0.0
            success_rate = el.get("success_rate", 0.0)
            # Decay: reduce confidence if not seen recently
            last_seen = el.get("last_seen", 0)
            days_ago = (time.time() - last_seen) / 86400
            if days_ago > 30:
                success_rate *= 0.5
            if days_ago > 90:
                return 0.0
            return success_rate

    def get_element_coords(self, app_name: str, element_label: str) -> Optional[tuple]:
        """Get cached coordinates for an element. Returns (x, y) or None."""
        with self._lock:
            app = self._kb.get("apps", {}).get(app_name, {})
            el = app.get("elements", {}).get(element_label, {})
            if not el:
                return None
            # Check resolution-specific coords first
            res_coords = el.get("screen_resolutions", {}).get(self._resolution)
            if res_coords:
                return (res_coords["x"], res_coords["y"])
            # Fall back to average
            if "avg_x" in el and "avg_y" in el:
                return (el["avg_x"], el["avg_y"])
            return None

    def get_task_template(self, app_name: str, task: str) -> Optional[dict]:
        """Get a cached task template if it has high success rate."""
        with self._lock:
            app = self._kb.get("apps", {}).get(app_name, {})
            templates = app.get("common_tasks", {})
            # Fuzzy match task name
            task_lower = task.lower()
            for key, template in templates.items():
                if task_lower in key.lower() or key.lower() in task_lower:
                    if template.get("success_rate", 0) > 0.8:
                        return template
            return None

    def get_known_failures(self, app_name: str) -> list:
        """Get known failure patterns for an app (used to improve Planner prompts)."""
        with self._lock:
            app = self._kb.get("apps", {}).get(app_name, {})
            return app.get("known_failures", [])

    # ── Distillation (runs after session ends) ────────────────────────

    def distill_session(self):
        """Run the self-improvement loop. Zero API calls. Background thread."""
        threading.Thread(target=self._distill, daemon=True).start()

    def _distill(self):
        """Process session events into compressed knowledge."""
        if not self._session_log:
            return

        with self._lock:
            apps = self._kb.setdefault("apps", {})

            for event in self._session_log:
                app_name = event.get("app_name", "")
                if not app_name:
                    continue

                app = apps.setdefault(app_name, {
                    "elements": {},
                    "common_tasks": {},
                    "known_failures": [],
                })

                # Step 1: Element coordinate learning
                if event["type"] == "element_found":
                    label = event.get("element_label", "")
                    x = event.get("x", 0)
                    y = event.get("y", 0)
                    if label and x and y:
                        el = app["elements"].setdefault(label, {
                            "avg_x": x, "avg_y": y,
                            "success_rate": 1.0,
                            "total_attempts": 0,
                            "success_count": 0,
                            "fail_count": 0,
                            "screen_resolutions": {},
                            "last_seen": 0,
                        })
                        # Rolling average
                        old_count = el["total_attempts"]
                        el["avg_x"] = int((el["avg_x"] * old_count + x) / (old_count + 1))
                        el["avg_y"] = int((el["avg_y"] * old_count + y) / (old_count + 1))
                        el["total_attempts"] += 1
                        el["success_count"] += 1
                        el["success_rate"] = el["success_count"] / el["total_attempts"]
                        el["last_seen"] = time.time()
                        # Resolution-specific
                        res = event.get("resolution", self._resolution)
                        el["screen_resolutions"][res] = {"x": x, "y": y}

                # Step 2: Element failure learning
                elif event["type"] == "element_not_found":
                    label = event.get("element_label", "")
                    if label:
                        el = app["elements"].setdefault(label, {
                            "avg_x": 0, "avg_y": 0,
                            "success_rate": 0.0,
                            "total_attempts": 0,
                            "success_count": 0,
                            "fail_count": 0,
                            "screen_resolutions": {},
                            "last_seen": 0,
                        })
                        el["total_attempts"] += 1
                        el["fail_count"] += 1
                        el["success_rate"] = el["success_count"] / max(el["total_attempts"], 1)
                        el["last_seen"] = time.time()

                # Step 3: Task pattern learning
                elif event["type"] == "task_complete":
                    task_name = event.get("task", "")
                    steps = event.get("steps", [])
                    success = event.get("success", False)
                    if task_name:
                        task = app["common_tasks"].setdefault(task_name, {
                            "steps": [],
                            "success_rate": 0.0,
                            "times_requested": 0,
                            "avg_steps_needed": 0,
                        })
                        task["times_requested"] += 1
                        if success and steps:
                            task["steps"] = steps
                            old_sr = task["success_rate"]
                            old_n = task["times_requested"] - 1
                            task["success_rate"] = (old_sr * old_n + 1.0) / task["times_requested"]
                            task["avg_steps_needed"] = len(steps)

                # Step 4: Failure pattern learning
                elif event["type"] == "step_failed":
                    element = event.get("element_label", "")
                    reason = event.get("reason", "")
                    if element and reason:
                        failures = app["known_failures"]
                        # Check if same failure seen before
                        found = False
                        for f in failures:
                            if f["element"] == element:
                                f["occurrences"] += 1
                                f["reason"] = reason
                                found = True
                                break
                        if not found:
                            failures.append({
                                "element": element,
                                "reason": reason,
                                "fix": "",
                                "occurrences": 1,
                            })

            # Step 5: Prune stale data
            now = time.time()
            for app_name, app in list(apps.items()):
                for label, el in list(app.get("elements", {}).items()):
                    days = (now - el.get("last_seen", 0)) / 86400
                    if days > 90:
                        del app["elements"][label]
                    elif days > 30:
                        el["success_rate"] *= 0.5

            self._kb["global_patterns"]["last_distilled"] = time.strftime("%Y-%m-%dT%H:%M:%SZ")
            self._save()

        print(f"[memory] Session distilled. {self._get_stats()}", flush=True)
        self._session_log = []

    # ── Routines (recorded user workflows) ────────────────────────────

    @staticmethod
    def _normalize_routine_name(name: str) -> str:
        """Normalize a routine name for matching: lowercase, stripped, no trailing 'routine'."""
        n = (name or "").strip().lower()
        # Trim a trailing " routine" so "figma routine" and "figma" match the same entry
        if n.endswith(" routine"):
            n = n[:-len(" routine")].strip()
        return n

    def save_routine(self, name: str, app_name: str, steps: list[dict]) -> None:
        """Save a recorded routine under a normalized name."""
        key = self._normalize_routine_name(name)
        if not key or not steps:
            return
        with self._lock:
            routines = self._kb.setdefault("routines", {})
            routines[key] = {
                "name": key,
                "display_name": name.strip(),
                "app_name": app_name,
                "created_at": time.time(),
                "resolution": self._resolution,
                "steps": steps,
                "times_replayed": 0,
            }
            self._save()
        self._fire_changed()
        print(f"[memory] Saved routine '{key}' with {len(steps)} steps", flush=True)

    def get_routine(self, name: str) -> Optional[dict]:
        """Fuzzy-match a routine by name. Returns the full routine dict or None."""
        query = self._normalize_routine_name(name)
        if not query:
            return None
        with self._lock:
            routines = self._kb.get("routines", {})
            if query in routines:
                return routines[query]
            # Fuzzy: substring either direction
            for key, routine in routines.items():
                if query in key or key in query:
                    return routine
            return None

    def mark_routine_replayed(self, name: str) -> None:
        key = self._normalize_routine_name(name)
        with self._lock:
            routine = self._kb.get("routines", {}).get(key)
            if routine:
                routine["times_replayed"] = routine.get("times_replayed", 0) + 1
                self._save()

    def update_routine_steps(self, name: str, new_steps: list) -> bool:
        """Replace an existing routine's steps in-place. Used when replay
        fails and we've healed the routine with fresh docs from Tavily.

        Keeps the original steps as `previous_steps` for debugging and
        bumps a `healed_count` so we can tell users when we've auto-fixed
        something for them. Returns True if the routine existed and was
        updated, False otherwise.
        """
        key = self._normalize_routine_name(name)
        if not new_steps:
            return False
        with self._lock:
            routine = self._kb.get("routines", {}).get(key)
            if not routine:
                return False
            routine["previous_steps"] = routine.get("steps", [])
            routine["steps"] = new_steps
            routine["healed_count"] = routine.get("healed_count", 0) + 1
            routine["last_healed_at"] = time.time()
            self._save()
        print(f"[memory] Healed routine '{key}' — replaced {len(routine['previous_steps'])} steps with {len(new_steps)}", flush=True)
        return True

    def list_routines(self) -> list[str]:
        with self._lock:
            return list(self._kb.get("routines", {}).keys())

    def list_routines_full(self) -> list[dict]:
        """Return the full routine dicts as a list, for GUI consumption.
        Each dict is a shallow copy — callers shouldn't mutate the KB."""
        with self._lock:
            return [dict(r) for r in self._kb.get("routines", {}).values()]

    def rename_routine(self, old_name: str, new_name: str) -> tuple[bool, str]:
        """Rename a routine. Returns (ok, error_message).
        Preserves all metadata (created_at, times_replayed, steps)."""
        old_key = self._normalize_routine_name(old_name)
        new_key = self._normalize_routine_name(new_name)
        if not old_key or not new_key:
            return False, "Name can't be empty."
        if old_key == new_key:
            return True, ""  # no-op
        with self._lock:
            routines = self._kb.get("routines", {})
            if old_key not in routines:
                return False, f"Routine '{old_name}' not found."
            if new_key in routines:
                return False, f"A routine called '{new_name}' already exists."
            routine = routines.pop(old_key)
            routine["name"] = new_key
            routine["display_name"] = new_name.strip()
            routines[new_key] = routine
            self._save()
        self._fire_changed()
        print(f"[memory] Renamed routine '{old_key}' -> '{new_key}'", flush=True)
        return True, ""

    # ── Change hooks (for GUI / cloud sync) ───────────────────────────

    def on_routine_changed(self, callback) -> None:
        """Register a zero-arg callback that fires when any routine changes."""
        if not hasattr(self, "_change_listeners"):
            self._change_listeners = []
        self._change_listeners.append(callback)

    def _fire_changed(self) -> None:
        for cb in getattr(self, "_change_listeners", []):
            try:
                cb()
            except Exception as e:
                print(f"[memory] change listener error: {e}", flush=True)

    @staticmethod
    def _routine_signature(steps: list[dict]) -> tuple:
        """A signature is the ordered tuple of normalized step labels.
        Two routines with the same signature do the same thing."""
        sig = []
        for s in (steps or []):
            label = (s.get("label") or "").strip().lower()
            if label:
                sig.append(label)
        return tuple(sig)

    def find_duplicate_routine(self, steps: list[dict]) -> Optional[dict]:
        """Return an existing routine with the same step sequence, or None.

        Match is on the ordered tuple of (lowercased) step labels. Empty
        signatures never match. Coordinates, timestamps, app, and the
        routine's own name are all ignored.
        """
        target_sig = self._routine_signature(steps)
        if not target_sig:
            return None
        with self._lock:
            for key, routine in self._kb.get("routines", {}).items():
                existing_sig = self._routine_signature(routine.get("steps", []))
                if existing_sig and existing_sig == target_sig:
                    return routine
        return None

    def delete_routine(self, name: str) -> bool:
        key = self._normalize_routine_name(name)
        with self._lock:
            routines = self._kb.get("routines", {})
            if key in routines:
                del routines[key]
                self._save()
                deleted = True
            else:
                deleted = False
        if deleted:
            self._fire_changed()
        return deleted

    # ── Learned vocabulary (for Whisper prompt biasing) ───────────────

    # Words Whisper reliably handles — we don't need to bias toward these,
    # and storing them wastes prompt space.
    _VOCAB_STOP_WORDS = frozenset([
        "the", "a", "an", "and", "or", "but", "if", "then", "of", "to", "in",
        "on", "at", "by", "for", "with", "from", "as", "is", "it", "its",
        "this", "that", "these", "those", "i", "me", "my", "you", "your",
        "he", "she", "we", "us", "our", "they", "them", "their", "what",
        "which", "who", "when", "where", "why", "how", "so", "just", "do",
        "can", "will", "would", "could", "should", "have", "has", "had",
        "be", "been", "being", "am", "are", "was", "were", "some", "any",
        "all", "no", "not", "yes", "like", "um", "uh", "oh", "well", "you",
        "know", "please", "bro", "here", "there", "into", "onto", "now",
        "get", "got", "make", "made", "go", "going", "went", "come", "came",
    ])

    def learn_vocabulary(self, transcript: str) -> None:
        """Record words from a successful command for future prompt biasing.

        Called after a command executes successfully — the fact that it worked
        is evidence Whisper heard it correctly, so these are words the user
        actually says in real commands.
        """
        if not transcript:
            return
        import re
        words = re.findall(r"[a-zA-Z][a-zA-Z'\-]{2,}", transcript.lower())
        with self._lock:
            vocab = self._kb.setdefault("learned_vocabulary", {})
            for w in words:
                if w in self._VOCAB_STOP_WORDS:
                    continue
                vocab[w] = vocab.get(w, 0) + 1

    def get_vocabulary_hint(self, top_n: int = 15) -> list[str]:
        """Return the top-N most frequently used words for Whisper's prompt."""
        with self._lock:
            vocab = self._kb.get("learned_vocabulary", {})
            if not vocab:
                return []
            sorted_words = sorted(vocab.items(), key=lambda kv: kv[1], reverse=True)
            return [w for w, _ in sorted_words[:top_n]]

    # ── Utility ───────────────────────────────────────────────────────

    def wipe(self):
        """Delete all learned data."""
        with self._lock:
            self._kb = {
                "apps": {},
                "routines": {},
                "learned_vocabulary": {},
                "global_patterns": {"last_distilled": None},
            }
            self._save()
        print("[memory] Knowledge base wiped", flush=True)
