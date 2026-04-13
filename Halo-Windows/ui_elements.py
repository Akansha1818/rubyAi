"""Find UI elements using Windows UI Automation — exact pixel coordinates."""

import ctypes
import ctypes.wintypes
import sys

# Fix COM threading mode before pywinauto imports comtypes
if sys.platform == "win32":
    try:
        ctypes.windll.ole32.CoInitializeEx(0, 0)
    except OSError:
        pass

import pywinauto
from pywinauto.application import Application

user32 = ctypes.windll.user32


def get_foreground_hwnd():
    """Get the handle of the foreground window."""
    return user32.GetForegroundWindow()


def find_window_by_app(app_name: str):
    """Find a window handle by app name (searches all visible windows)."""
    app_lower = app_name.lower()
    result = []

    def enum_callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.lower()
                # Match app name in window title
                if app_lower in title:
                    # Get window size to prefer main windows over tooltips
                    rect = ctypes.wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    w = rect.right - rect.left
                    h = rect.bottom - rect.top
                    if w > 200 and h > 200:  # Skip tiny windows
                        result.append((hwnd, buf.value, w * h))
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(enum_callback), 0)

    if result:
        # Prefer the largest window (main window, not tooltip)
        result.sort(key=lambda x: x[2], reverse=True)
        return result[0][0]
    return None


_element_cache = {"app": None, "elements": [], "time": 0}
CACHE_TTL = 5.0  # seconds — longer cache = fewer slow UIA walks
MIN_USEFUL_SCAN = 10  # scans smaller than this are treated as broken (Electron glitch)

def get_ui_elements(app_name: str = None, max_elements=500) -> list[dict]:
    """Get UI elements with caching to avoid repeated slow UIA walks.

    Key behaviors:
    - Cached results are reused for CACHE_TTL seconds
    - Broken scans (fewer than MIN_USEFUL_SCAN elements) NEVER overwrite a
      previously-good cache — this keeps Electron apps usable when pywinauto
      randomly returns empty results partway through a session
    """
    import time as _time
    now = _time.time()

    # Serve from cache if fresh and non-empty
    if (app_name == _element_cache["app"]
        and _element_cache["elements"]
        and (now - _element_cache["time"]) < CACHE_TTL):
        return _element_cache["elements"]

    result = _get_ui_elements_uncached(app_name, max_elements)

    # Only update cache when we got a useful result. Keep the last good
    # scan alive if the new one is broken (happens on Electron apps).
    if len(result) >= MIN_USEFUL_SCAN:
        _element_cache["app"] = app_name
        _element_cache["elements"] = result
        _element_cache["time"] = now
        return result
    else:
        # New scan is broken — fall back to last good scan if we have one
        if (app_name == _element_cache["app"]
            and _element_cache["elements"]):
            print(f"[ui] Scan broken ({len(result)}) — reusing cached "
                  f"{len(_element_cache['elements'])} elements", flush=True)
            return _element_cache["elements"]
        # No fallback available — return whatever we got
        return result

def _get_ui_elements_uncached(app_name: str = None, max_elements=500) -> list[dict]:
    """Get UI elements. If app_name given, find that app's window specifically."""
    try:
        hwnd = None

        # Try to find specific app window first
        if app_name:
            hwnd = find_window_by_app(app_name)
            if hwnd:
                print(f"[ui] Found '{app_name}' window", flush=True)

        # Fallback to foreground
        if not hwnd:
            hwnd = get_foreground_hwnd()

        if not hwnd:
            print("[ui] No window found", flush=True)
            return []

        app = Application(backend='uia').connect(handle=hwnd)
        window = app.window(handle=hwnd)
        children = window.descendants()

        elements = []
        seen_labels = set()  # Deduplicate

        for c in children[:max_elements]:
            try:
                name = c.window_text()
                if not name or len(name) > 80:
                    continue
                rect = c.rectangle()
                if rect.width() < 3 or rect.height() < 3:
                    continue
                # Skip off-screen elements
                if rect.left < -100 or rect.top < -100:
                    continue
                mid = rect.mid_point()

                # Deduplicate by label+position
                key = f"{name}_{mid.x}_{mid.y}"
                if key in seen_labels:
                    continue
                seen_labels.add(key)

                elements.append({
                    "label": name,
                    "x": mid.x,
                    "y": mid.y,
                    "width": rect.width(),
                    "height": rect.height(),
                    "type": c.friendly_class_name(),
                })
            except Exception:
                continue

        print(f"[ui] Got {len(elements)} elements", flush=True)
        return elements
    except Exception as e:
        print(f"[ui] Error: {e}", flush=True)
        return []


def find_element_by_name(target: str, elements: list[dict] = None) -> dict | None:
    """Find a UI element by fuzzy name matching. Returns exact screen coordinates."""
    if elements is None:
        elements = get_ui_elements()

    target_lower = target.lower().strip()
    if not target_lower:
        return None

    # Pass 1: exact match (case-insensitive)
    for el in elements:
        if el["label"].lower().strip() == target_lower:
            return el

    # For short targets (numbers, single words < 4 chars), only accept exact match
    if len(target_lower) < 4:
        return None

    # Pass 2: target contained in label or vice versa
    best = None
    best_score = 0
    for el in elements:
        label = el["label"].lower().strip()

        # Contains match
        if target_lower in label:
            score = len(target_lower) / len(label)
            if score > best_score:
                best_score = score
                best = el
        elif label in target_lower:
            score = len(label) / len(target_lower) * 0.9
            if score > best_score:
                best_score = score
                best = el

        # Word overlap
        t_words = set(target_lower.split())
        l_words = set(label.lower().split())
        overlap = len(t_words & l_words)
        if overlap > 0:
            score = overlap / max(len(t_words), 1) * 0.8
            if score > best_score:
                best_score = score
                best = el

    return best if best_score > 0.25 else None
