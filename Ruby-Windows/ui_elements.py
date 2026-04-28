
import ctypes
import ctypes.wintypes
import sys

if sys.platform == "win32":
    try:
        ctypes.windll.ole32.CoInitializeEx(0, 0)
    except OSError:
        pass

import pywinauto
from pywinauto.application import Application

user32 = ctypes.windll.user32

def get_foreground_hwnd():
    return user32.GetForegroundWindow()

def find_window_by_app(app_name: str):
    app_lower = app_name.lower()
    result = []

    def enum_callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.lower()
                if app_lower in title:
                    rect = ctypes.wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    w = rect.right - rect.left
                    h = rect.bottom - rect.top
                    if w > 200 and h > 200:
                        result.append((hwnd, buf.value, w * h))
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(enum_callback), 0)

    if result:
        result.sort(key=lambda x: x[2], reverse=True)
        return result[0][0]
    return None

_element_cache = {"app": None, "elements": [], "time": 0}
CACHE_TTL = 5.0
MIN_USEFUL_SCAN = 10

def get_ui_elements(app_name: str = None, max_elements=500) -> list[dict]:
    import time as _time
    now = _time.time()

    if (app_name == _element_cache["app"]
        and _element_cache["elements"]
        and (now - _element_cache["time"]) < CACHE_TTL):
        return _element_cache["elements"]

    result = _get_ui_elements_uncached(app_name, max_elements)

    if len(result) >= MIN_USEFUL_SCAN:
        _element_cache["app"] = app_name
        _element_cache["elements"] = result
        _element_cache["time"] = now
        return result
    else:
        if (app_name == _element_cache["app"]
            and _element_cache["elements"]):
            print(f"[ui] Scan broken ({len(result)}) — reusing cached "
                  f"{len(_element_cache['elements'])} elements", flush=True)
            return _element_cache["elements"]
        return result

def _get_ui_elements_uncached(app_name: str = None, max_elements=500) -> list[dict]:
    try:
        hwnd = None

        if app_name:
            hwnd = find_window_by_app(app_name)
            if hwnd:
                print(f"[ui] Found '{app_name}' window", flush=True)

        if not hwnd:
            hwnd = get_foreground_hwnd()

        if not hwnd:
            print("[ui] No window found", flush=True)
            return []

        app = Application(backend='uia').connect(handle=hwnd)
        window = app.window(handle=hwnd)
        children = window.descendants()

        elements = []
        seen_labels = set()

        for c in children[:max_elements]:
            try:
                name = c.window_text()
                if not name or len(name) > 80:
                    continue
                rect = c.rectangle()
                if rect.width() < 3 or rect.height() < 3:
                    continue
                if rect.left < -100 or rect.top < -100:
                    continue
                mid = rect.mid_point()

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

import re as _re

_WRAPPER_PREFIXES = (
    "more ", "new ", "add ", "all ", "open ", "close ",
    "find ", "search ", "show ", "hide ", "edit ",
    "insert ", "delete ", "remove ",
)

def find_element_by_name(target: str, elements: list[dict] = None,
                          strict: bool = False, backend=None,
                          app_name: str = "", context: str = "") -> dict | None:
    if elements is None:
        elements = get_ui_elements()

    target_lower = target.lower().strip()
    if not target_lower:
        return None

    if strict:
        return _find_strict(target_lower, elements, backend, app_name, context)

    return _find_loose(target_lower, elements)

_CLICKABLE_TYPES = {
    "Button", "ButtonControl", "SplitButton", "SplitButtonControl",
    "MenuItem", "MenuItemControl", "TabItem", "TabItemControl",
    "Hyperlink", "HyperlinkControl", "CheckBox", "CheckBoxControl",
    "RadioButton", "RadioButtonControl", "ListItem", "ListItemControl",
    "TreeItem", "TreeItemControl", "ToolBar", "ToolBarControl",
}

_CLICKABLE_ROLES_WEB = {
    "button", "link", "tab", "menuitem", "option", "checkbox", "radio",
    "switch", "combobox", "searchbox", "textbox", "listitem",
}
_CLICKABLE_TAGS_WEB = {"a", "button", "input", "select", "textarea", "summary"}
_CONTAINER_ROLES_WEB = {"main", "nav", "article", "section", "region", "group", "banner", "none", "presentation"}

def _rank_clickable(el: dict) -> int:
    t = (el.get("type") or "").strip()
    if t in _CLICKABLE_TYPES:
        return 3
    if any(k in t for k in ("Button", "Menu", "Tab", "Link", "Item")):
        return 2
    if t in ("Group", "Pane", "Custom", "Image", "Document", "Window"):
        return 0

    role = (el.get("role") or "").strip().lower()
    tag = (el.get("tag") or "").strip().lower()
    if role in _CLICKABLE_ROLES_WEB or tag in _CLICKABLE_TAGS_WEB:
        return 3
    if role in _CONTAINER_ROLES_WEB or tag in ("div", "span", "section", "article", "nav", "main"):
        return 0

    return 1

_TARGET_ALIASES = {
    "table":    ["table", "tables", "insert table", "table split button", "add table"],
    "tables":   ["tables", "table", "insert table", "table split button"],
    "picture":  ["picture", "pictures", "insert picture", "insert pictures", "insert pictures split button"],
    "pictures": ["pictures", "picture", "insert picture", "insert pictures", "insert pictures split button"],
    "chart":    ["chart", "charts", "insert chart"],
    "icon":     ["icon", "icons", "insert icon", "insert icons"],
    "icons":    ["icons", "icon", "insert icon", "insert icons"],
    "shapes":   ["shapes", "shape", "insert shape", "insert shapes"],
    "shape":    ["shape", "shapes", "insert shape", "insert shapes"],
    "link":     ["link", "hyperlink", "insert link", "insert hyperlink"],
    "hyperlink":["hyperlink", "link", "insert hyperlink", "insert link"],
    "header":   ["header", "insert header", "header & footer"],
    "footer":   ["footer", "insert footer", "header & footer"],
    "comment":  ["comment", "new comment", "insert comment"],
    "equation": ["equation", "insert equation", "equation split button"],
    "textbox":  ["text box", "textbox", "insert text box"],
    "text box": ["text box", "textbox", "insert text box"],
    "file":     ["file", "file tab"],
    "home":     ["home", "home tab"],
    "insert":   ["insert", "insert tab"],
    "layout":   ["layout", "page layout", "layout tab"],
    "design":   ["design", "design tab"],
    "view":     ["view", "view tab"],
}

def _expand_target_variants(target: str) -> list:
    t = target.strip()
    if not t:
        return []
    low = t.lower()

    if low in _TARGET_ALIASES:
        return _TARGET_ALIASES[low]

    variants = [t]
    if low.endswith("s") and len(low) > 3:
        variants.append(t[:-1])
    else:
        variants.append(t + "s")
    for prefix in ("Insert ", "Add ", "New ", "Create "):
        variants.append(prefix + t)
    return variants

def _find_loose(target_lower: str, elements: list[dict]) -> dict | None:
    exact_matches = [el for el in elements
                     if el["label"].lower().strip() == target_lower]
    if exact_matches:
        exact_matches.sort(key=_rank_clickable, reverse=True)
        return exact_matches[0]

    for variant in _expand_target_variants(target_lower):
        vlow = variant.lower().strip()
        if vlow == target_lower:
            continue
        variant_matches = [el for el in elements
                           if el["label"].lower().strip() == vlow]
        if variant_matches:
            variant_matches.sort(key=_rank_clickable, reverse=True)
            return variant_matches[0]

    if len(target_lower) < 4:
        return None

    scored: list[tuple[float, int, dict]] = []

    for el in elements:
        label = el["label"].lower().strip()
        if not label:
            continue

        colon_penalty = 0.2 if ":" in label else 1.0

        score = 0.0
        if target_lower in label:
            score = max(score, len(target_lower) / len(label))
        elif label in target_lower:
            score = max(score, len(label) / len(target_lower) * 0.9)
        def _real_words(s: str) -> set:
            return {w for w in s.split() if any(c.isalnum() for c in w) and len(w) > 1}
        t_words = _real_words(target_lower)
        l_words = _real_words(label)
        overlap = t_words & l_words
        if overlap:
            fraction = len(overlap) / max(len(t_words), 1)
            if fraction > 0.5 or len(t_words) == 1:
                score = max(score, fraction * 0.8)
        score *= colon_penalty

        if score > 0:
            scored.append((score, _rank_clickable(el), el))

    if not scored:
        return None
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best_score, _, best = scored[0]
    return best if best_score > 0.25 else None

def _find_strict(target_lower: str, elements: list[dict],
                 backend=None, app_name: str = "", context: str = "") -> dict | None:
    for el in elements:
        if el["label"].lower().strip() == target_lower:
            return el

    if len(target_lower) < 4:
        return None

    best = None
    best_score = 0.0
    target_pattern = _re.compile(r"\b" + _re.escape(target_lower) + r"\b", _re.IGNORECASE)

    for el in elements:
        label_raw = (el.get("label") or "").strip()
        if not label_raw:
            continue
        label_lower = label_raw.lower()

        if any(label_lower.startswith(pfx) for pfx in _WRAPPER_PREFIXES):
            continue

        if target_pattern.search(label_lower):
            score = len(target_lower) / max(len(label_lower), len(target_lower))
            if abs(len(label_lower) - len(target_lower)) <= 3:
                score += 0.2
            if score > best_score:
                best_score = score
                best = el

    if best is not None and best_score >= 0.45:
        return best

    for el in elements:
        label_raw = (el.get("label") or "").strip()
        if not label_raw:
            continue
        label_lower = label_raw.lower()

        if target_lower in label_lower:
            score = len(target_lower) / len(label_lower)
            if any(label_lower.startswith(pfx) for pfx in _WRAPPER_PREFIXES):
                score *= 0.4
            if score > best_score:
                best_score = score
                best = el
        elif label_lower in target_lower:
            score = len(label_lower) / len(target_lower) * 0.85
            if score > best_score:
                best_score = score
                best = el

    if best is not None and best_score > 0.45:
        return best

    _unused = (backend, app_name, context)

    return best if best_score > 0.45 else None
