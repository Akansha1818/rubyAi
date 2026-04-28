
import threading
import time

from step_watcher import _get_shared_hook

class RoutineRecorder:

    MATCH_RADIUS = 60
    MIN_GAP_SEC = 0.35
    MIN_USEFUL_SCAN = 15

    def __init__(self, get_elements_fn):
        self._get_elements = get_elements_fn
        self._steps: list[dict] = []
        self._thread = None
        self._running = False
        self._app_name = ""
        self._last_click_time = 0.0
        self._last_seen_click = None
        self._last_good_scan: list[dict] = []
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
        cx, cy = click_xy
        try:
            elements = self._get_elements()
        except Exception as e:
            print(f"[recorder] Element scan failed: {e}", flush=True)
            elements = []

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
        with self._lock:
            self._steps.append({
                "label": label,
                "x": cx,
                "y": cy,
                "action": "click",
            })
        print(f"[recorder]   · {len(self._steps)}. '{label}' click=({cx},{cy}) elem=({best.get('x')},{best.get('y')})", flush=True)
