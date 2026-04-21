"""Routine cloud sync — pull-on-launch + push-on-write.

Offline-first: all writes go to local knowledge_base.json first,
then get pushed to Supabase in the background. If the push fails
(offline, 500, etc.), the write is queued in a local outbox file
and retried on next launch.

Conflict resolution: last-write-wins on updated_at.
"""

import json
import os
import sys
import threading
import time
from typing import Optional

import requests


def _outbox_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
    return os.path.join(base, "Ruby", "sync_outbox.json")


class RoutineSync:
    """Handles bidirectional routine sync between local KB and Supabase."""

    def __init__(self, auth_client, memory_store):
        """
        auth_client: an AuthClient instance (for auth_header + is_signed_in)
        memory_store: a MemoryStore instance (for local routine CRUD)
        """
        self._auth = auth_client
        self._memory = memory_store
        self._backend = auth_client._backend
        self._outbox_path = _outbox_path()
        self._lock = threading.Lock()

    # ── Pull on launch ────────────────────────────────────────────

    def pull_on_launch(self):
        """Fetch cloud routines and merge with local. Call once after signin."""
        if not self._auth.is_signed_in:
            return

        try:
            resp = requests.get(
                f"{self._backend}/api/routines/list",
                headers=self._auth.auth_header(),
                timeout=15,
            )
            if resp.status_code != 200:
                print(f"[sync] pull failed: {resp.status_code}", flush=True)
                return
            cloud_routines = resp.json().get("routines", [])
        except requests.RequestException as e:
            print(f"[sync] pull failed (offline?): {e}", flush=True)
            return

        local_routines = {r["name"]: r for r in self._memory.list_routines_full()}
        push_queue = []
        pulled = 0

        for cr in cloud_routines:
            name = cr.get("name", "")
            if not name:
                continue
            cloud_updated = cr.get("updated_at", "")
            local = local_routines.get(name)

            if local is None:
                # Cloud has it, local doesn't → pull
                self._memory.save_routine(
                    name,
                    cr.get("app_name", ""),
                    cr.get("steps", []),
                )
                pulled += 1
            else:
                # Both have it → compare updated_at (last-write-wins)
                local_updated = local.get("updated_at", local.get("created_at", ""))
                if cloud_updated > str(local_updated):
                    # Cloud is newer → overwrite local
                    self._memory.save_routine(name, cr.get("app_name", ""), cr.get("steps", []))
                    pulled += 1
                elif str(local_updated) > cloud_updated:
                    # Local is newer → push
                    push_queue.append(local)

        # Local routines not in cloud → push
        cloud_names = {cr.get("name", "") for cr in cloud_routines}
        for name, local in local_routines.items():
            if name not in cloud_names:
                push_queue.append(local)

        if pulled:
            print(f"[sync] pulled {pulled} routines from cloud", flush=True)

        # Push local-newer routines
        for routine in push_queue:
            self._push_routine(routine)

        # Flush any pending outbox items from previous offline sessions
        self._flush_outbox()

        print(f"[sync] launch sync complete: {pulled} pulled, {len(push_queue)} pushed", flush=True)

    # ── Push on write ─────────────────────────────────────────────

    def push(self, routine: dict):
        """Push a single routine to cloud. Called on save/rename/replay-count-bump.
        Fire-and-forget in a background thread."""
        if not self._auth.is_signed_in:
            return
        threading.Thread(target=self._push_routine, args=(routine,), daemon=True).start()

    def delete_remote(self, name: str):
        """Delete a routine from cloud by name."""
        if not self._auth.is_signed_in:
            return
        threading.Thread(target=self._delete_remote, args=(name,), daemon=True).start()

    # ── Internal ──────────────────────────────────────────────────

    def _push_routine(self, routine: dict):
        payload = {
            "name": routine.get("name", ""),
            "display_name": routine.get("display_name", ""),
            "app_name": routine.get("app_name", ""),
            "steps": routine.get("steps", []),
            "resolution": routine.get("resolution", ""),
            "times_replayed": routine.get("times_replayed", 0),
            "updated_at": routine.get("updated_at", time.strftime("%Y-%m-%dT%H:%M:%SZ")),
        }
        try:
            resp = requests.post(
                f"{self._backend}/api/routines/upsert",
                json=payload,
                headers=self._auth.auth_header(),
                timeout=10,
            )
            if resp.status_code == 200:
                return
            print(f"[sync] push failed ({resp.status_code}): {resp.text[:100]}", flush=True)
        except requests.RequestException as e:
            print(f"[sync] push failed (offline?): {e}", flush=True)

        # Queue for retry
        self._add_to_outbox({"action": "upsert", "routine": payload})

    def _delete_remote(self, name: str):
        try:
            resp = requests.post(
                f"{self._backend}/api/routines/delete",
                json={"name": name},
                headers=self._auth.auth_header(),
                timeout=10,
            )
            if resp.status_code == 200:
                return
        except requests.RequestException:
            pass
        self._add_to_outbox({"action": "delete", "name": name})

    def _add_to_outbox(self, item: dict):
        with self._lock:
            outbox = self._load_outbox()
            outbox.append(item)
            self._save_outbox(outbox)

    def _flush_outbox(self):
        with self._lock:
            outbox = self._load_outbox()
        if not outbox:
            return
        remaining = []
        for item in outbox:
            action = item.get("action")
            try:
                if action == "upsert":
                    resp = requests.post(
                        f"{self._backend}/api/routines/upsert",
                        json=item.get("routine", {}),
                        headers=self._auth.auth_header(),
                        timeout=10,
                    )
                    if resp.status_code != 200:
                        remaining.append(item)
                elif action == "delete":
                    resp = requests.post(
                        f"{self._backend}/api/routines/delete",
                        json={"name": item.get("name", "")},
                        headers=self._auth.auth_header(),
                        timeout=10,
                    )
                    if resp.status_code != 200:
                        remaining.append(item)
            except requests.RequestException:
                remaining.append(item)
        with self._lock:
            self._save_outbox(remaining)
        flushed = len(outbox) - len(remaining)
        if flushed:
            print(f"[sync] flushed {flushed} outbox items", flush=True)

    def _load_outbox(self) -> list:
        try:
            with open(self._outbox_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def _save_outbox(self, data: list):
        try:
            os.makedirs(os.path.dirname(self._outbox_path), exist_ok=True)
            with open(self._outbox_path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except OSError:
            pass
