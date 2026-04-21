"""Routine recorder — observes clicks and converts each into a step.

Usage:
    rec = RoutineRecorder(get_elements_fn)
    rec.start(app_name)
    # ... user clicks around ...
    steps = rec.stop()
    memory.save_routine("figma routine", app_name, steps)
"""

import threading
import time

from step_watcher import _get_shared_hook


class RoutineRecorder:
    """Listens for left clicks and snapshots the closest UI element each time."""

    MATCH_RADIUS = 60  # pixels — click must be within this of an element center
    MIN_GAP_SEC = 0.35  # debounce rapid double-clicks
    MIN_USEFUL_SCAN = 15  # a scan with fewer elements than this is considered broken

    def __init__(self, get_elements_fn):
        """get_elements_fn() -> list[dict] — re-scan UI elements on demand."""
        self._get_elements = get_elements_fn
        self._steps: list[dict] = []
        self._thread = None
        self._running = False
        self._app_name = ""
        self._last_click_time = 0.0
        self._last_seen_click = None
        self._last_good_scan: list[dict] = []  # fallback when current scan breaks
        self._lock = threading.Lock()

    def start(self, app_name: str):
        if self._running:
            return
        self._app_name = app_name
        self._steps = []
        self._running = True
        self._last_click_time = 0.0
        self._last_seen_click = None

        hook = _get_shared_hook()
        hook.last_click_xy = None

        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        print(f"[recorder] Recording started for {app_name}", flush=True)

    def stop(self) -> list[dict]:
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)
        print(f"[recorder] Recording stopped — {len(self._steps)} steps", flush=True)
        return list(self._steps)

    def is_recording(self) -> bool:
        return self._running

    def _run(self):
        hook = _get_shared_hook()
        while self._running:
            click = hook.last_click_xy
            if click and click != self._last_seen_click:
                now = time.time()
                if now - self._last_click_time > self.MIN_GAP_SEC:
                    self._last_click_time = now
                    self._last_seen_click = click
                    self._capture(click)
            time.sleep(0.05)

    def _capture(self, click_xy: tuple):
        """Turn a click into a step by matching it to the nearest UI element."""
        cx, cy = click_xy
        try:
            elements = self._get_elements()
        except Exception as e:
            print(f"[recorder] Element scan failed: {e}", flush=True)
            elements = []

        # If the current scan looks broken (tiny), use the last good one.
        # Electron apps like Figma often fail UIA walks partway through.
        if len(elements) < self.MIN_USEFUL_SCAN and self._last_good_scan:
            print(f"[recorder] Scan too small ({len(elements)}) — using last good scan "
                  f"({len(self._last_good_scan)} elements)", flush=True)
            elements = self._last_good_scan
        elif len(elements) >= self.MIN_USEFUL_SCAN:
            self._last_good_scan = elements

        best = None
        best_dist = 1e9
        for e in elements:
            ex = e.get("x", 0)
            ey = e.get("y", 0)
            d = (ex - cx) ** 2 + (ey - cy) ** 2
            if d < best_dist:
                best_dist = d
                best = e

        if best is None:
            # No elements at all — store raw coords so replay still works
            with self._lock:
                self._steps.append({
                    "label": f"point ({cx}, {cy})",
                    "x": cx, "y": cy,
                    "action": "click",
                    "unmatched": True,
                })
            print(f"[recorder]   · {len(self._steps)}. raw coords ({cx},{cy})", flush=True)
            return

        dist_px = best_dist ** 0.5
        if dist_px > self.MATCH_RADIUS:
            # Click landed somewhere we didn't recognize — store coords anyway
            # so replay at least points roughly there.
            with self._lock:
                self._steps.append({
                    "label": f"point ({cx}, {cy})",
                    "x": cx,
                    "y": cy,
                    "action": "click",
                    "unmatched": True,
                })
            print(f"[recorder]   · unmatched click ({cx},{cy})", flush=True)
            return

        label = best.get("label", "")
        # Store the USER'S actual click coordinates, not the matched element's
        # center. UIA often returns multiple elements with the same label
        # (ribbon button vs. dropdown menu container) and the centers can be
        # 100+ px off from where the user actually clicked. The label is for
        # re-finding the element on replay; the (x,y) is the safety fallback.
        with self._lock:
            self._steps.append({
                "label": label,
                "x": cx,
                "y": cy,
                "action": "click",
            })
        print(f"[recorder]   · {len(self._steps)}. '{label}' click=({cx},{cy}) elem=({best.get('x')},{best.get('y')})", flush=True)
