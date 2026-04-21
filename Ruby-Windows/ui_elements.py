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


import re as _re


# Wrapper-prefixed labels that are almost always semantically different from
# their bare-word counterparts. "More Options" ≠ "Options", "Add Row" ≠ "Row".
# Used by strict mode (video-learned routine replay) to avoid false matches
# when the narrator said an exact word.
_WRAPPER_PREFIXES = (
    "more ", "new ", "add ", "all ", "open ", "close ",
    "find ", "search ", "show ", "hide ", "edit ",
    "insert ", "delete ", "remove ",
)


def find_element_by_name(target: str, elements: list[dict] = None,
                          strict: bool = False, backend=None,
                          app_name: str = "", context: str = "") -> dict | None:
    """Find a UI element by fuzzy name matching. Returns exact screen coordinates.

    Two matching modes:

    LOOSE (default) — used by guide flow and recorded-routine replay:
      1. Exact match (case-insensitive)
      2. Substring match (target in label, or label in target)
      3. Word-set overlap
      Scores everything, returns best match above 0.25 threshold.
      Permissive — "Options" will match "More Options" if nothing better exists.

    STRICT (opt-in) — used by video-learned routine replay:
      1. Exact match
      2. Whole-word match in short labels, REJECTING wrapper-prefixed labels
         (so "Options" never matches "More Options")
      3. Pass 2 substring fallback but penalizes wrapper prefixes
      4. LLM fallback (if `backend` is provided) — asks the LLM to pick the
         best candidate by index from a short list. Handles non-English UIs
         and novel wrapper patterns the hardcoded list doesn't know about.
      Only returns a match with higher confidence.

    backend: optional BackendClient instance for LLM fallback in strict mode
    app_name / context: extra hints fed to the LLM when the fallback fires
    """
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
    """Higher = more clickable. Used to break ties when multiple elements
    share the same label. Works for BOTH desktop UIA (type field) AND
    browser extension (role + tag fields)."""
    # Desktop UIA path
    t = (el.get("type") or "").strip()
    if t in _CLICKABLE_TYPES:
        return 3
    if any(k in t for k in ("Button", "Menu", "Tab", "Link", "Item")):
        return 2
    if t in ("Group", "Pane", "Custom", "Image", "Document", "Window"):
        return 0

    # Browser path — role / tag from extension
    role = (el.get("role") or "").strip().lower()
    tag = (el.get("tag") or "").strip().lower()
    if role in _CLICKABLE_ROLES_WEB or tag in _CLICKABLE_TAGS_WEB:
        return 3
    if role in _CONTAINER_ROLES_WEB or tag in ("div", "span", "section", "article", "nav", "main"):
        return 0

    return 1


# Explicit alias table for common Office/Web ribbon commands that UIA
# labels differently than the planner says. User-provided in §61 — a
# whitelist is more precise than generic suffix/prefix rules alone.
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
    """Return a list of label variants to try when the exact target doesn't
    match. Uses the explicit _TARGET_ALIASES table first, then falls back
    to generic rules (plural/singular + action prefixes).
    """
    t = target.strip()
    if not t:
        return []
    low = t.lower()

    # 1. Explicit alias table — most reliable
    if low in _TARGET_ALIASES:
        return _TARGET_ALIASES[low]

    # 2. Generic rules for everything else
    variants = [t]
    if low.endswith("s") and len(low) > 3:
        variants.append(t[:-1])  # "Pictures" → "Picture"
    else:
        variants.append(t + "s")  # "Table" → "Tables"
    for prefix in ("Insert ", "Add ", "New ", "Create "):
        variants.append(prefix + t)
    return variants


def _find_loose(target_lower: str, elements: list[dict]) -> dict | None:
    """Original loose matcher — permissive substring/overlap scoring."""
    # Pass 1: exact match — prefer clickable controls over containers.
    # Word's UIA tree has multiple "Pictures" entries (group header + button);
    # we want the button, not the header.
    exact_matches = [el for el in elements
                     if el["label"].lower().strip() == target_lower]
    if exact_matches:
        exact_matches.sort(key=_rank_clickable, reverse=True)
        return exact_matches[0]

    # Pass 1.5: try common variants (plural/singular/prefixed) as exact matches
    # before falling through to substring fuzzy scoring. Catches cases like
    # target="Table" where Word's ribbon labels the button "Tables" or
    # "Insert Table".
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

    # Pass 2: substring / word overlap with clickable preference.
    # Score each element, then pick the one with the best score — breaking
    # ties by preferring clickable controls (Button > Group > Custom).
    scored: list[tuple[float, int, dict]] = []

    for el in elements:
        label = el["label"].lower().strip()
        if not label:
            continue

        # Penalize "Label: Value" status readouts (e.g. "Visibility: Global").
        # These are often in profile/settings pages showing current state —
        # not clickable menu items. We apply a HARD penalty (0.2) so they
        # only win if there's literally nothing else. Don't hard-reject
        # because some apps use "Label: Value" for actionable rows.
        colon_penalty = 0.2 if ":" in label else 1.0

        score = 0.0
        # Contains match
        if target_lower in label:
            score = max(score, len(target_lower) / len(label))
        elif label in target_lower:
            score = max(score, len(label) / len(target_lower) * 0.9)
        # Word overlap — require MAJORITY of target words to overlap.
        # Filter out punctuation-only "words" like "&" / "-" / "/" so they
        # don't inflate overlap scores. "Settings & Privacy" overlapping
        # with "Privacy & Terms" on {"&", "privacy"} was matching wrong.
        def _real_words(s: str) -> set:
            return {w for w in s.split() if any(c.isalnum() for c in w) and len(w) > 1}
        t_words = _real_words(target_lower)
        l_words = _real_words(label)
        overlap = t_words & l_words
        if overlap:
            fraction = len(overlap) / max(len(t_words), 1)
            if fraction > 0.5 or len(t_words) == 1:
                score = max(score, fraction * 0.8)
        # Apply colon penalty — "Visibility: Global" scores lower than "Visibility"
        score *= colon_penalty

        if score > 0:
            scored.append((score, _rank_clickable(el), el))

    if not scored:
        return None
    # Sort by (score desc, clickable rank desc)
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best_score, _, best = scored[0]
    return best if best_score > 0.25 else None


def _find_strict(target_lower: str, elements: list[dict],
                 backend=None, app_name: str = "", context: str = "") -> dict | None:
    """Strict matcher — whole-word matches only, rejects wrapper prefixes.
    Falls back to LLM candidate-picker if local passes don't produce a match.

    Used when we have high confidence in the target label (video-learned
    routines). The narrator said "File" — we should match "File" or
    "File Tab", never "New File" or "Open File".
    """
    # Pass 1: exact match (wins even in strict mode)
    for el in elements:
        if el["label"].lower().strip() == target_lower:
            return el

    if len(target_lower) < 4:
        # Short targets — only exact match counts; LLM fallback not useful
        return None

    # Pass 2: whole-word match, skip wrapper-prefixed labels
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
        # Confident fast-path hit
        return best

    # Pass 3: substring fallback, but wrapper prefixes heavily penalized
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

    # ── Pass 4: LLM fallback ────────────────────────────────────────
    # Hardcoded rules failed or weren't confident. Ask the LLM to pick
    # the best candidate by INDEX from a short list. This handles
    # non-English UIs, novel wrapper patterns, and semantic edge cases
    # the hardcoded list doesn't cover.
    if backend is None:
        # No backend client → can't call LLM, return whatever local match we have
        return best if best_score > 0.3 else None

    # Build a deduplicated, non-empty candidate list (max 25 items)
    seen_labels = set()
    candidate_elements = []
    candidate_labels = []
    for el in elements:
        label = (el.get("label") or "").strip()
        if not label or len(label) > 120:
            continue
        key = label.lower()
        if key in seen_labels:
            continue
        seen_labels.add(key)
        candidate_elements.append(el)
        candidate_labels.append(label)
        if len(candidate_labels) >= 25:
            break

    if not candidate_labels:
        return None

    try:
        print(f"[ui] strict matcher LLM fallback for '{target_lower}' ({len(candidate_labels)} candidates)", flush=True)
        result = backend.match_element(
            target=target_lower,
            candidates=candidate_labels,
            app_name=app_name or "Unknown",
            context=context or "",
        )
        idx = int((result or {}).get("index", -1))
        reason = (result or {}).get("reason", "")
        if 0 <= idx < len(candidate_elements):
            chosen = candidate_elements[idx]
            print(f"[ui] LLM picked '{chosen.get('label', '?')}' — {reason}", flush=True)
            return chosen
        else:
            print(f"[ui] LLM said no match — {reason}", flush=True)
    except Exception as e:
        print(f"[ui] LLM match fallback failed: {e}", flush=True)

    # LLM said no match OR call failed. Return the best local candidate only
    # if it was at least marginally confident.
    return best if best_score > 0.3 else None
