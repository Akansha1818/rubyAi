"""Action-gated step advancement.

Watches for signals that the user actually performed the step (clicked the
target element) instead of blindly advancing on a timer.

Signals, in priority order:
  1. Mouse click near target coordinates (Win32 low-level hook)
  2. Foreground window or focused-element change
  3. New UI elements appearing (menu opened, dialog opened)
  4. Target element vanishing / label changing

Any ONE signal is enough to advance. Timeout falls through and caller decides
whether to keep waiting or force-advance.
"""

import ctypes
import ctypes.wintypes
import threading
import time

user32 = ctypes.windll.user32

# Win32 low-level mouse hook
WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202

# Declare Win32 signatures explicitly — on 64-bit Python, lParam is a 64-bit
# pointer that doesn't fit in the default c_int. Without argtypes set, ctypes
# raises OverflowError on every real mouse event.
user32.CallNextHookEx.argtypes = [
    ctypes.wintypes.HHOOK, ctypes.c_int,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
]
user32.CallNextHookEx.restype = ctypes.wintypes.LPARAM

user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int, ctypes.c_void_p,
    ctypes.wintypes.HINSTANCE, ctypes.wintypes.DWORD,
]
user32.SetWindowsHookExW.restype = ctypes.wintypes.HHOOK

user32.UnhookWindowsHookEx.argtypes = [ctypes.wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = ctypes.wintypes.BOOL


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", _POINT),
        ("mouseData", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


LowLevelMouseProc = ctypes.WINFUNCTYPE(
    ctypes.wintypes.LPARAM, ctypes.c_int,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
)


class _MouseHook:
    """Win32 low-level mouse hook running in a dedicated thread.

    Captures left-click coordinates into `last_click_xy`. Message pump runs
    until `stop()` is called.
    """

    def __init__(self):
        self.last_click_xy = None
        self._hook_id = None
        self._thread = None
        self._running = False
        self._proc_ref = None  # keep reference so GC doesn't kill the callback

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._hook_id:
            try:
                user32.UnhookWindowsHookEx(self._hook_id)
            except Exception:
                pass
            self._hook_id = None

    def _run(self):
        def _proc(nCode, wParam, lParam):
            if nCode >= 0 and wParam == WM_LBUTTONUP:
                data = ctypes.cast(lParam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                self.last_click_xy = (data.pt.x, data.pt.y)
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._proc_ref = LowLevelMouseProc(_proc)
        self._hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc_ref, None, 0)
        if not self._hook_id:
            print("[watcher] Failed to install mouse hook", flush=True)
            return

        # Pump messages until stopped
        msg = ctypes.wintypes.MSG()
        while self._running:
            # PeekMessage with remove so we don't block forever
            if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0x0001):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.01)


# Single shared hook — cheap to leave running for the whole session
_shared_hook: _MouseHook | None = None
_hook_lock = threading.Lock()


def _get_shared_hook() -> _MouseHook:
    global _shared_hook
    with _hook_lock:
        if _shared_hook is None:
            _shared_hook = _MouseHook()
            _shared_hook.start()
        return _shared_hook


def shutdown_hook():
    global _shared_hook
    with _hook_lock:
        if _shared_hook is not None:
            _shared_hook.stop()
            _shared_hook = None


class StepWatcher:
    """Waits until evidence the user did the step, then returns.

    Primary signal is ALWAYS a real mouse click — UI diffing alone is too
    noisy in dynamic apps like VS Code where tooltips, cursors, and minimap
    churn dozens of elements per second. UI diffs only count as a SECONDARY
    confirmation for an already-registered click.
    """

    CLICK_RADIUS = 80  # pixels — generous enough to cover full-width ribbon tabs
    POLL_INTERVAL = 0.1  # seconds between polls
    MIN_GRACE = 0.25  # minimum delay before a click can count — just enough to prevent race with cursor animation

    def __init__(self, get_elements_fn, is_running_fn):
        """
        get_elements_fn() -> list[dict]   re-scans UI elements
        is_running_fn()   -> bool          returns False if user said stop/skip
        """
        self._get_elements = get_elements_fn
        self._is_running = is_running_fn

    def snapshot(self, elements: list[dict]) -> set:
        """Build a quick fingerprint of the current UI — labels + rough position."""
        snap = set()
        for e in elements:
            label = e.get("label", "")
            x = (e.get("x", 0) // 20) * 20  # bucket to reduce noise
            y = (e.get("y", 0) // 20) * 20
            snap.add((label, x, y))
        return snap

    def _foreground_hwnd(self) -> int:
        return user32.GetForegroundWindow()

    def wait_for_step_complete(
        self,
        target_name: str,
        target_xy: tuple,
        pre_snapshot: set,
        timeout: float = 30.0,
        click_radius: int = None,
    ) -> bool:
        """Block until the user clicks (near target or causes big UI change).

        Strict policy: we REQUIRE a click. UI churn alone never advances,
        because dynamic apps like VS Code generate constant element diffs
        from cursor blink, tooltips, scroll indicators, etc.

        click_radius: optional per-call override. Used when the matched
        UI element is a long descriptive label whose actual clickable
        control is somewhere nearby — caller passes a wider radius.
        """
        radius = click_radius if click_radius is not None else self.CLICK_RADIUS
        hook = _get_shared_hook()
        # Flush any stale click from before this step
        hook.last_click_xy = None

        # Brief settle after cursor animation — kept short for responsiveness.
        time.sleep(0.15)
        start = time.time()
        tx, ty = target_xy
        click_xy = None

        while self._is_running() and (time.time() - start) < timeout:
            elapsed = time.time() - start

            # ONLY signal that ever advances: a click within radius of the target.
            click = hook.last_click_xy
            if click and click != click_xy:
                click_xy = click
                cx, cy = click

                if abs(cx - tx) <= radius and abs(cy - ty) <= radius:
                    if elapsed >= self.MIN_GRACE:
                        print(f"[watcher] click ({cx},{cy}) near target ({tx},{ty}) r={radius} — advance", flush=True)
                        return True
                    # Too early — ignore and keep waiting
                else:
                    print(f"[watcher] click ({cx},{cy}) off-target ({tx},{ty}) r={radius} — still waiting", flush=True)
                    hook.last_click_xy = None

            time.sleep(self.POLL_INTERVAL)

        print(f"[watcher] timeout after {timeout:.0f}s — no click near target", flush=True)
        return False
