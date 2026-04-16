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

# Win32 low-level keyboard hook
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104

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

LowLevelKeyboardProc = ctypes.WINFUNCTYPE(
    ctypes.wintypes.LPARAM, ctypes.c_int,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
)


class _InputHook:
    """Win32 low-level mouse + keyboard hooks running in a dedicated thread.

    - `last_click_xy` — last left-click coordinate
    - `keystroke_count` — monotonic counter of keydown events, used by the
      StepWatcher to detect when the user is typing into a field for
      text-input steps (no click involved).
    """

    def __init__(self):
        self.last_click_xy = None
        self.keystroke_count = 0
        self._mouse_hook_id = None
        self._kb_hook_id = None
        self._thread = None
        self._running = False
        self._mouse_proc_ref = None
        self._kb_proc_ref = None

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._mouse_hook_id:
            try:
                user32.UnhookWindowsHookEx(self._mouse_hook_id)
            except Exception:
                pass
            self._mouse_hook_id = None
        if self._kb_hook_id:
            try:
                user32.UnhookWindowsHookEx(self._kb_hook_id)
            except Exception:
                pass
            self._kb_hook_id = None

    def _run(self):
        def _mouse_proc(nCode, wParam, lParam):
            if nCode >= 0 and wParam == WM_LBUTTONUP:
                data = ctypes.cast(lParam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                self.last_click_xy = (data.pt.x, data.pt.y)
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        def _kb_proc(nCode, wParam, lParam):
            if nCode >= 0 and (wParam == WM_KEYDOWN or wParam == WM_SYSKEYDOWN):
                self.keystroke_count += 1
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._mouse_proc_ref = LowLevelMouseProc(_mouse_proc)
        self._mouse_hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc_ref, None, 0)
        if not self._mouse_hook_id:
            print("[watcher] Failed to install mouse hook", flush=True)
            return

        self._kb_proc_ref = LowLevelKeyboardProc(_kb_proc)
        self._kb_hook_id = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc_ref, None, 0)
        if not self._kb_hook_id:
            print("[watcher] Failed to install keyboard hook (typing detection disabled)", flush=True)

        # Pump messages until stopped
        msg = ctypes.wintypes.MSG()
        while self._running:
            if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0x0001):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.01)


# Backward-compat alias — existing code imports _MouseHook
_MouseHook = _InputHook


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
    MIN_GRACE = 0.15  # minimum delay before a click can count — just enough to prevent race with cursor animation
    TEXT_INPUT_ADVANCE_SEC = 2.0  # advance after this much typing for text-input steps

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
        is_text_input: bool = False,
    ) -> bool:
        """Block until the user finishes this step.

        Detection signals:
        - Click within CLICK_RADIUS of target (primary signal)
        - For text-input steps: active typing → advance after TEXT_INPUT_ADVANCE_SEC
          of sustained activity followed by pause
        - Foreground window change (secondary signal — big UI state shift)

        click_radius: optional per-call override for wider targets.
        is_text_input: True if the step is "type X" — then we advance on keystrokes
        instead of requiring a click.
        """
        # Resolve click radius: explicit override > user setting > class default
        if click_radius is not None:
            radius = click_radius
        else:
            try:
                from settings import settings as _settings
                radius = int(_settings.get("click_radius", self.CLICK_RADIUS))
            except Exception:
                radius = self.CLICK_RADIUS
        try:
            from settings import settings as _settings2
            text_advance = float(_settings2.get("text_input_advance_sec", self.TEXT_INPUT_ADVANCE_SEC))
        except Exception:
            text_advance = self.TEXT_INPUT_ADVANCE_SEC
        hook = _get_shared_hook()
        hook.last_click_xy = None
        initial_keystroke_count = hook.keystroke_count

        # Brief settle after cursor animation
        time.sleep(0.1)
        start = time.time()
        tx, ty = target_xy
        click_xy = None
        last_keystroke_time = 0.0

        while self._is_running() and (time.time() - start) < timeout:
            elapsed = time.time() - start

            # ── Signal 1: click near target ─────────────────────────
            click = hook.last_click_xy
            if click and click != click_xy:
                click_xy = click
                cx, cy = click

                if abs(cx - tx) <= radius and abs(cy - ty) <= radius:
                    # Any click near target is intentional — accept it even
                    # during MIN_GRACE. The grace period was causing first
                    # clicks to be silently dropped, forcing users to click
                    # twice. If the click is within our target circle, it's
                    # a deliberate action, not a race-condition artifact.
                    print(f"[watcher] click ({cx},{cy}) near target ({tx},{ty}) r={radius} — advance", flush=True)
                    return True
                else:
                    print(f"[watcher] click ({cx},{cy}) off-target ({tx},{ty}) r={radius} — still waiting", flush=True)
                    hook.last_click_xy = None

            # ── Signal 2: keystroke-based advance for "type X" steps ──
            if is_text_input:
                current_count = hook.keystroke_count
                if current_count > initial_keystroke_count:
                    last_keystroke_time = time.time()
                    # Wait until the user pauses typing for TEXT_INPUT_ADVANCE_SEC,
                    # indicating they're done with this field
                if last_keystroke_time > 0 and (time.time() - last_keystroke_time) >= text_advance:
                    typed = current_count - initial_keystroke_count
                    print(f"[watcher] text input complete ({typed} keystrokes + {text_advance}s pause) — advance", flush=True)
                    return True

            time.sleep(self.POLL_INTERVAL)

        print(f"[watcher] timeout after {timeout:.0f}s — no completion signal", flush=True)
        return False
