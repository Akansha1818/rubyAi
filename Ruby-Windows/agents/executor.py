"""Agent 2 — Executor: Finds UI elements, speaks, then moves cursor."""

import re as _re
from memory import MemoryStore
from ui_elements import find_element_by_name
from overlay import RubyOverlay
from voice_output import VoiceOutputManager
from backend_client import BackendClient
from screen_capture import grab_screen_b64


_STEP_HINT_STOPWORDS = {
    # Action verbs (not targets)
    "click", "type", "enter", "write", "press", "tap", "select", "choose",
    "input", "paste", "hover", "drag", "drop", "scroll", "go", "open",
    # Articles / prepositions / pronouns
    "the", "a", "an", "this", "that", "on", "in", "at", "to", "into",
    "your", "my", "of", "for", "with", "some", "any", "and", "or",
    # Generic modifiers (kept minimal — "email", "recipient", "body" ARE
    # often the real target hint, so DON'T stopword them).
    "text", "value", "it", "here", "there",
}


_CLICKABLE_UIA_TYPES_FOR_SNAP = {
    "Button", "ButtonControl", "SplitButton", "SplitButtonControl",
    "MenuItem", "MenuItemControl", "TabItem", "TabItemControl",
    "Hyperlink", "HyperlinkControl", "CheckBox", "CheckBoxControl",
    "RadioButton", "RadioButtonControl", "ListItem", "ListItemControl",
    "ToolBar", "ToolBarControl",
}


def _find_nearby_clickable(x: int, y: int, elements: list, radius: int = 60) -> dict | None:
    """When vision lands on a decorative label (StaticText, etc.), scan the
    UIA element list for a clickable control within `radius` pixels and
    return the closest one. Desktop apps only — used to recover from
    vision hitting ribbon row labels instead of the actual button.
    """
    best = None
    best_dist = radius + 1
    for el in elements:
        el_type = (el.get("type") or "").strip()
        is_clickable = (
            el_type in _CLICKABLE_UIA_TYPES_FOR_SNAP
            or any(k in el_type for k in ("Button", "Menu", "Tab", "Link", "Item"))
        )
        if not is_clickable:
            continue
        ex, ey = el.get("x", -9999), el.get("y", -9999)
        dx, dy = ex - x, ey - y
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < best_dist:
            best_dist = dist
            best = el
    return best


def _target_plausible_in_scan(target: str, elements: list) -> bool:
    """Rule #4 from the architecture: verify the target (or a plausible
    alias) actually exists in the current UI scan before we trust cached
    coordinates or fall through to vision. Without this, stale cache
    returns old coords for elements no longer on screen.

    A target is plausible if at least one scanned element either:
      - Has a label that contains the target (or vice versa), OR
      - Shares a meaningful word (>2 chars, alphanumeric) with the target
    """
    t = (target or "").strip().lower()
    if not t or not elements:
        return False
    t_words = {w for w in t.split() if len(w) > 2 and any(c.isalnum() for c in w)}
    for el in elements:
        label = (el.get("label") or "").strip().lower()
        if not label:
            continue
        if t in label or label in t:
            return True
        if t_words:
            l_words = {w for w in label.split() if len(w) > 2 and any(c.isalnum() for c in w)}
            if t_words & l_words:
                return True
    return False


def _extract_hint_words(step_text: str) -> list:
    """Pull meaningful target-ish words from the step instruction.
    "Type recipient's email in the To field" -> ["To", "field"]"""
    if not step_text:
        return []
    words = _re.findall(r"[A-Za-z']+", step_text)
    out = []
    for w in words:
        low = w.lower().strip("'")
        if not low or low in _STEP_HINT_STOPWORDS:
            continue
        out.append(w)
    return out


def _extract_label_from_description(desc: str, step_hint: str = "") -> str:
    """Pull the element's canonical label out of a visual description.

    Priority:
      1. Quoted substring ("Compose", "To field")
      2. If step_hint is given, prefer ANY word sequence (lowercase or
         capitalized) that overlaps with meaningful hint words — this is
         the key disambiguation for cases like "Type in the email body":
         step hint = ["email", "body"], vision desc says "the email body
         area below the Compose window" → we want "email body", not
         "Compose".
      3. First capitalized run as fallback.

    step_hint: the step instruction. Hint words are meaningful tokens
    from the step after filtering filler (stopwords). See _extract_hint_words.
    """
    if not desc:
        return ""
    # 1. Quoted label — always wins
    quoted = _re.search(r'["\'“”‘’]([^"\'“”‘’]{1,30})["\'“”‘’]', desc)
    if quoted:
        return quoted.group(1).strip()

    text = desc.strip()
    text = _re.sub(r'^(the|a|an|this)\s+', '', text, flags=_re.IGNORECASE)

    # 2. Hint-driven match — look in desc for sequences containing the hint words.
    hint_words = [w.lower() for w in _extract_hint_words(step_hint)]
    if hint_words:
        desc_lower = text.lower()
        # Try multi-word hint phrases first (e.g. "email body", "to field")
        # by checking if consecutive hint words appear together in the desc.
        for i in range(len(hint_words)):
            for j in range(len(hint_words), i, -1):
                phrase = " ".join(hint_words[i:j])
                if phrase and phrase in desc_lower:
                    # Return in title case so downstream DOM match is
                    # case-insensitive but readable in logs.
                    return phrase
        # Single-word hint fallback — return first hint word that actually
        # appears in the description.
        for w in hint_words:
            if w in desc_lower:
                return w

    # 3. Capitalized fallback — first proper-noun-like run
    candidates = _re.findall(
        r'\b([A-Z][a-zA-Z]{0,20}(?:\s+[A-Z][a-zA-Z]{0,20}){0,2})\b',
        text,
    )
    for c in candidates:
        cleaned = _re.sub(
            r'\s+(Button|Icon|Tab|Menu|Link|Field|Area)$', '', c,
            flags=_re.IGNORECASE,
        ).strip()
        if cleaned:
            return cleaned

    return ""


class ExecutorAgent:
    """Flow: Find element → Speak instruction → Move cursor."""

    def __init__(self, overlay: RubyOverlay, voice: VoiceOutputManager,
                 memory: MemoryStore, backend: BackendClient | None = None):
        self.overlay = overlay
        self.voice = voice
        self.memory = memory
        self.backend = backend
        self.cancelled = False
        # Index of the step the session intro already announced — executor
        # won't re-speak it. Set by app.py before starting the loop.
        self.intro_spoken_index = 0

    def cancel(self):
        self.cancelled = True

    def reset(self):
        self.cancelled = False

    def execute(self, step_index: int, step_text: str, target_name: str,
                app_name: str, all_elements: list[dict],
                strict_match: bool = False,
                recorded_xy: tuple | None = None,
                vision_description: str = "",
                is_browser_step: bool = False) -> dict:
        """Find the target element, speak the step, move the cursor.

        strict_match: when True, use the strict element matcher (whole-word
        match + wrapper-prefix rejection + LLM fallback).

        vision_description: for BROWSER hybrid mode — a rich visual
        description from the vision LLM ("the blue Compose button in the
        top-left sidebar above Inbox"). When provided, executor first
        extracts the quoted/emphasized label from this description and
        uses it as the primary target, falling back to `target_name` only
        if that fails. Re-matches against DOM labels — accurate coords,
        no coordinate drift from the vision model.
        """
        self.reset()
        result = {
            "success": False,
            "element_found": False,
            "coordinates": {"x": 0, "y": 0},
            "tts_ok": True,
            "matched_label": "",  # what UI element actually matched
        }

        if self.cancelled:
            return result

        # HYBRID: try vision's extracted label FIRST, but fall through to the
        # planner's original target if vision doesn't find a match. Neither
        # label alone is reliable — vision has visual context but sometimes
        # extracts a generic word ("Profile"), planner has the DOM label
        # but sometimes it's wrong ("Account menu"). Trying both in order
        # is more accurate than committing to one.
        original_target = target_name  # preserved for fallback after vision miss
        vision_target = ""

        def _semantically_similar(vision_t: str, planner_t: str) -> bool:
            """Guard: never let vision rename the target to something that's
            not semantically close to what the planner asked for.
            Prevents disasters like 'Contact and basic info' → 'Me' where
            the vision extracted a completely unrelated short word.

            Considered similar if:
              - One contains the other (substring), OR
              - They share ≥50% of their meaningful words
            """
            v = (vision_t or "").strip().lower()
            p = (planner_t or "").strip().lower()
            if not v or not p:
                return False
            if v == p:
                return True
            if v in p or p in v:
                return True
            v_words = {w for w in v.split() if any(c.isalnum() for c in w) and len(w) > 1}
            p_words = {w for w in p.split() if any(c.isalnum() for c in w) and len(w) > 1}
            if not v_words or not p_words:
                return False
            overlap = v_words & p_words
            # Need overlap to be ≥50% of BOTH sets (symmetric similarity)
            return (
                len(overlap) / len(v_words) >= 0.5
                and len(overlap) / len(p_words) >= 0.5
            )

        # HYBRID LIVE (upfront) — browser step 2+ has no upfront description
        # because the initial screenshot was taken before step 1's click
        # opened the modal. Describe from the CURRENT screenshot right now.
        # Gated on is_browser_step so desktop apps (Word/VS Code) don't
        # pay the vision cost on every step.
        if is_browser_step and not vision_description and self.backend and step_index > 0:
            try:
                # Heuristic: step index > 0 means we're mid-flow. Try a live
                # describe using the CURRENT screen state.
                shot = grab_screen_b64()
                if shot:
                    live_result = self.backend.describe_elements(
                        shot, [step_text], app_name=app_name
                    )
                    live_descs = live_result.get("descriptions", []) if isinstance(live_result, dict) else []
                    if live_descs and live_descs[0]:
                        vision_description = live_descs[0]
                        print(f"[executor] HYBRID live describe: '{vision_description[:80]}'", flush=True)
            except Exception as e:
                print(f"[executor] HYBRID live describe error: {e}", flush=True)

        if vision_description:
            vision_target = _extract_label_from_description(
                vision_description, step_hint=step_text,
            )
            if vision_target and vision_target.lower() != (target_name or "").lower():
                # Only trust vision-extracted target if it's semantically
                # similar to what the planner asked for. Otherwise keep the
                # planner target — it's more trustworthy than a short,
                # unrelated word the vision model happened to mention.
                # Examples this blocks:
                #   planner 'Contact and basic info', vision 'Me'  → REJECT
                #   planner 'Profile viewing options', vision 'Me' → REJECT
                #   planner 'Settings & Privacy', vision 'Settings' → ALLOW (similar)
                if _semantically_similar(vision_target, target_name):
                    print(
                        f"[executor] HYBRID trying vision target '{vision_target}' "
                        f"first (planner said '{target_name}')",
                        flush=True,
                    )
                    target_name = vision_target
                else:
                    print(
                        f"[executor] HYBRID rejecting vision target '{vision_target}' "
                        f"— not similar to planner '{target_name}', keeping planner",
                        flush=True,
                    )
                    vision_target = ""  # don't use as fallback either

        # STEP 1: Find the element FIRST (fast — no speech yet)
        cx, cy = 0, 0
        found = False

        # Replay fast-path: target label "point (x, y)" means the recorder
        # stored raw coords because no UI element matched at record time.
        # Skip UI lookup and vision — go straight to the coordinates.
        if target_name and target_name.startswith("point ("):
            try:
                inside = target_name[target_name.index("(") + 1:target_name.rindex(")")]
                px, py = inside.split(",")
                cx, cy = int(px.strip()), int(py.strip())
                found = True
                print(f"[executor] RAW COORDS ({cx}, {cy})", flush=True)
                target_name = ""  # Suppress element_found logging — it's unmatched
            except (ValueError, IndexError):
                pass

        if target_name and not found:
            # Recorded routine fast path: trust the recorder over the cache.
            # The recorder captured the user's actual click. The element
            # cache may hold stale or fuzzy-matched coordinates from a
            # previous bad vision/UIA match. Use recorded coords directly.
            if recorded_xy and (recorded_xy[0] or recorded_xy[1]):
                cx, cy = int(recorded_xy[0]), int(recorded_xy[1])
                found = True
                print(f"[executor] RECORDED ({cx}, {cy}) for '{target_name}'", flush=True)

        if target_name and not found:
            # Pre-cache gate: verify the target PLAUSIBLY exists in the
            # current UI scan before serving cached coordinates.
            target_plausible = _target_plausible_in_scan(target_name, all_elements)

            # Check memory cache
            confidence = self.memory.get_element_confidence(app_name, target_name)
            cached = self.memory.get_element_coords(app_name, target_name)

            # STRONGER check: verify cached coords still point at the same
            # element. If no current scanned element sits near (cached_x, cached_y)
            # AND shares a label word with the target, the cache is stale —
            # LinkedIn redesigned, user is on a different page, etc.
            cache_coords_valid = False
            if cached and target_plausible:
                cached_x, cached_y = cached
                tol = 60  # pixels
                t_words = {
                    w for w in target_name.lower().split()
                    if len(w) > 2 and any(c.isalnum() for c in w)
                }
                for el in all_elements:
                    ex, ey = el.get("x", -999), el.get("y", -999)
                    if abs(ex - cached_x) <= tol and abs(ey - cached_y) <= tol:
                        el_label = (el.get("label") or "").lower()
                        el_words = {
                            w for w in el_label.split()
                            if len(w) > 2 and any(c.isalnum() for c in w)
                        }
                        if target_name.lower() in el_label or el_label in target_name.lower():
                            cache_coords_valid = True
                            break
                        if t_words and (t_words & el_words):
                            cache_coords_valid = True
                            break

            if (
                not strict_match
                and confidence > 0.85
                and cached
                and target_plausible
                and cache_coords_valid  # NEW — cached coords must still point at a matching element
            ):
                cx, cy = cached
                found = True
                print(f"[executor] CACHED ({cx}, {cy})", flush=True)
            elif cached and not target_plausible:
                print(
                    f"[executor] cache BYPASS — '{target_name}' not plausibly in current scan",
                    flush=True,
                )
            elif cached and not cache_coords_valid:
                print(
                    f"[executor] cache BYPASS — cached coords {cached} no longer match '{target_name}' in current scan",
                    flush=True,
                )
            else:
                # Try the fast generic matcher first (exact → variant →
                # fuzzy). Handles 80%+ of cases in ~20ms.
                matched = find_element_by_name(
                    target_name,
                    all_elements,
                    strict=strict_match,
                    backend=self.backend if strict_match else None,
                    app_name=app_name,
                    context=step_text,
                )

                # DYNAMIC ALIAS FALLBACK: if the fast matcher missed, ask
                # the backend LLM for app-specific label variants
                # (cached forever per app+target). Try each as exact match.
                # Catches UIA labels like "Insert Pictures Split Button"
                # that neither exact nor fuzzy matching would find for
                # target "Pictures". Only fires on miss → no cost when
                # the fast path works.
                if matched is None and not strict_match and self.backend:
                    try:
                        from alias_cache import alias_cache as _ac
                        aliases = _ac.get(app_name, target_name)
                        if not aliases:
                            aliases = self.backend.get_target_aliases(
                                target_name, app_name,
                            )
                            if aliases:
                                _ac.set(app_name, target_name, aliases)
                        if aliases:
                            print(
                                f"[executor] fast miss — trying LLM aliases: {aliases[:6]}",
                                flush=True,
                            )
                            for alias in aliases:
                                alias_l = alias.lower().strip()
                                if not alias_l or alias_l == target_name.lower():
                                    continue
                                hits = [
                                    el for el in all_elements
                                    if (el.get("label") or "").lower().strip() == alias_l
                                ]
                                if hits:
                                    from ui_elements import _rank_clickable
                                    hits.sort(key=_rank_clickable, reverse=True)
                                    matched = hits[0]
                                    print(
                                        f"[executor] alias HIT '{alias}' → "
                                        f"({matched.get('x')},{matched.get('y')}) "
                                        f"'{matched.get('label')}'",
                                        flush=True,
                                    )
                                    break
                    except Exception as _e:
                        print(f"[executor] alias expansion skipped: {_e}", flush=True)
                if matched:
                    matched_label = matched.get("label", "") or ""
                    # Reject obviously-junk matches: browser tab titles, URLs,
                    # browser task-manager labels. A real UI element label for
                    # "File" / "Options" / "YouTube Studio" is short and
                    # doesn't have window-title separators.
                    lower_label = matched_label.lower()
                    looks_like_trash = (
                        len(matched_label) > 60
                        # Window-title patterns: "Video Title - YouTube - Brave"
                        or " - youtube" in lower_label
                        or " - brave" in lower_label
                        or " - chrome" in lower_label
                        or " - firefox" in lower_label
                        or " - edge" in lower_label
                        or "memory usage" in lower_label
                        or "http://" in lower_label
                        or "https://" in lower_label
                    )
                    if looks_like_trash:
                        print(f"[executor] rejected trash UIA match: '{matched_label[:80]}'", flush=True)
                        matched = None
                    else:
                        cx, cy = matched["x"], matched["y"]
                        found = True
                        result["matched_label"] = matched_label
                        _el_type = matched.get("type", "?") if matched else "?"
                        print(f"[executor] FOUND ({cx}, {cy}) '{matched_label}' type={_el_type}", flush=True)
                if not found and recorded_xy and (recorded_xy[0] or recorded_xy[1]):
                    # Recorded routine fallback: the user actually clicked here
                    # at record time. Trust it before falling through to vision.
                    cx, cy = int(recorded_xy[0]), int(recorded_xy[1])
                    found = True
                    print(f"[executor] RECORDED FALLBACK ({cx}, {cy}) for '{target_name}'", flush=True)

                if not found:
                    # Vision fallback — only if a backend is available, the UI
                    # scan isn't empty, AND the user hasn't disabled it in settings.
                    try:
                        from settings import settings as _settings
                        vision_enabled = _settings.get("vision_fallback_enabled", True)
                    except Exception:
                        vision_enabled = True
                    if self.backend and len(all_elements) > 0 and vision_enabled:
                        print(f"[executor] '{target_name}' miss — trying vision", flush=True)
                        shot = grab_screen_b64()
                        if shot:
                            vresult = self.backend.get_vision(shot, app_name)
                            velems = vresult.get("elements", []) if isinstance(vresult, dict) else []
                            # Filter hallucinations — real UI labels are short and
                            # don't contain prompt-like syntax ("->", "[1]", etc)
                            velems = [
                                e for e in velems
                                if isinstance(e, dict)
                                and isinstance(e.get("label"), str)
                                and len(e["label"]) <= 40
                                and "->" not in e["label"]
                                and "[" not in e["label"]
                                and isinstance(e.get("x"), (int, float))
                                and isinstance(e.get("y"), (int, float))
                            ]
                            vmatch = find_element_by_name(target_name, velems) if velems else None
                            if vmatch:
                                cx, cy = int(vmatch["x"]), int(vmatch["y"])
                                # Reject obviously-junk coordinates:
                                #   (0,0) / near-origin — vision hallucination
                                #   y < 50 for desktop apps — title bar / chrome
                                reject_junk = cx <= 5 and cy <= 5
                                is_browser_app = app_name in ("Brave", "Chrome", "Firefox", "Edge")
                                reject_titlebar = cy < 50 and not is_browser_app
                                if reject_junk or reject_titlebar:
                                    reason = "junk" if reject_junk else "title-bar area"
                                    print(f"[executor] vision returned {reason} coords ({cx},{cy}) — rejecting", flush=True)
                                else:
                                    # Nearby-control recovery: if vision
                                    # landed on a decorative label, search
                                    # the UIA scan for a REAL clickable
                                    # within 60px and snap to that instead.
                                    # Desktop apps only — browser DOM "near"
                                    # positions aren't reliable for this.
                                    if not is_browser_app:
                                        snapped = _find_nearby_clickable(
                                            cx, cy, all_elements, radius=60,
                                        )
                                        if snapped is not None:
                                            sx, sy = snapped["x"], snapped["y"]
                                            slabel = snapped.get("label", "")
                                            print(
                                                f"[executor] vision ({cx},{cy}) snapped to nearby clickable "
                                                f"({sx},{sy}) '{slabel}'",
                                                flush=True,
                                            )
                                            cx, cy = sx, sy
                                    found = True
                                    print(f"[executor] VISION FOUND ({cx}, {cy}) '{vmatch.get('label', target_name)}'", flush=True)
                                    self.memory.log_event("vision_fallback_hit", {
                                        "app_name": app_name,
                                        "element_label": target_name,
                                        "x": cx, "y": cy,
                                    })
                    if not found:
                        print(f"[executor] '{target_name}' NOT FOUND", flush=True)

        # HYBRID FALLBACK: if vision extracted a label but nothing matched,
        # retry the UIA lookup with the planner's ORIGINAL target. Catches
        # cases where vision said "Profile" but the DOM label is "Account menu".
        if not found and vision_target and original_target and vision_target.lower() != original_target.lower():
            print(f"[executor] HYBRID fallback: retrying with planner target '{original_target}'", flush=True)
            matched = find_element_by_name(
                original_target, all_elements, strict=False,
            )
            if matched:
                matched_label = matched.get("label", "") or ""
                lower_label = matched_label.lower()
                looks_like_trash = (
                    len(matched_label) > 60
                    or " - youtube" in lower_label
                    or " - brave" in lower_label
                    or " - chrome" in lower_label
                    or " - firefox" in lower_label
                    or " - edge" in lower_label
                    or "http://" in lower_label
                    or "https://" in lower_label
                )
                if not looks_like_trash:
                    cx, cy = matched["x"], matched["y"]
                    found = True
                    result["matched_label"] = matched_label
                    target_name = original_target
                    print(f"[executor] HYBRID fallback FOUND ({cx}, {cy}) '{matched_label}'", flush=True)

        # HYBRID LIVE REDO: still not found? Take a FRESH screenshot of the
        # current UI state and re-describe JUST this step. The original batch
        # description was from the pre-click screenshot — if step N opens a
        # dialog (Compose modal, settings pane), the batch description is
        # stale. A live redo sees the actual current state.
        if (
            not found
            and vision_description  # means we're in the hybrid (browser) flow
            and self.backend
            and len(all_elements) > 0
        ):
            print(f"[executor] HYBRID live redo — stale batch description, re-describing current state", flush=True)
            try:
                shot = grab_screen_b64()
                if shot:
                    live_result = self.backend.describe_elements(
                        shot, [step_text], app_name=app_name
                    )
                    live_descs = live_result.get("descriptions", []) if isinstance(live_result, dict) else []
                    if live_descs and live_descs[0]:
                        live_target = _extract_label_from_description(
                            live_descs[0], step_hint=step_text,
                        )
                        # Same similarity guard as main path — don't let a
                        # live re-describe rename the target to something
                        # unrelated.
                        if live_target and not _semantically_similar(live_target, original_target):
                            print(
                                f"[executor] HYBRID live redo rejecting '{live_target}' "
                                f"— not similar to '{original_target}'",
                                flush=True,
                            )
                            live_target = ""
                        if live_target:
                            print(f"[executor] HYBRID live redo extracted '{live_target}' from '{live_descs[0][:80]}'", flush=True)
                            matched = find_element_by_name(live_target, all_elements, strict=False)
                            if matched:
                                matched_label = matched.get("label", "") or ""
                                if len(matched_label) <= 60 and "http" not in matched_label.lower():
                                    cx, cy = matched["x"], matched["y"]
                                    found = True
                                    result["matched_label"] = matched_label
                                    target_name = live_target
                                    print(f"[executor] HYBRID live redo FOUND ({cx}, {cy}) '{matched_label}'", flush=True)
            except Exception as e:
                print(f"[executor] HYBRID live redo error: {e}", flush=True)

        if self.cancelled:
            return result

        # STEP 2+3: Speak AND animate cursor in parallel for subsequent steps.
        # On the intro step (index matches intro_spoken_index), app.py already
        # spoke the opening line — skip TTS here entirely. On other steps,
        # run TTS on a background thread while cursor animation starts
        # immediately. User hears "Next, click X" while watching the cursor
        # travel to X at the same time — saves ~500ms per step gap.
        #
        # We keep strict sequencing inside the thread: find → THEN speak.
        # The animate is the only thing parallelized with TTS, and only
        # after the element was verified found.
        is_intro_step = (step_index == self.intro_spoken_index)
        import threading as _threading

        if self.cancelled:
            return result

        # STEP 3: Move cursor (now or after speaking depending on intro)
        if found:
            if is_intro_step:
                # Intro step keeps strict sequence — cursor moves AFTER
                # app.py's opening line. No extra TTS here.
                self.overlay.animate_to(cx, cy, step_text)
            else:
                # Parallel: kick TTS on a background thread, animate now
                _threading.Thread(
                    target=self.voice.speak,
                    args=(f"Next, {step_text}",),
                    daemon=True,
                ).start()
                self.overlay.animate_to(cx, cy, step_text)
            result.update({"success": True, "element_found": True, "coordinates": {"x": cx, "y": cy}})
            self.memory.log_event("element_found", {
                "app_name": app_name, "element_label": target_name,
                "x": cx, "y": cy,
            })
        elif not target_name:
            # No specific target — narration-only. Still speak it.
            if not is_intro_step:
                _threading.Thread(
                    target=self.voice.speak,
                    args=(f"Next, {step_text}",),
                    daemon=True,
                ).start()
            self.overlay.show_step(step_text, 300, 200)
            result["success"] = True
        else:
            # Element wasn't found — log it and (non-intro) speak the
            # instruction blocking-style so the user has something to act on.
            if not is_intro_step:
                self.voice.speak_and_wait(f"Next, {step_text}")
            self.memory.log_event("element_not_found", {
                "app_name": app_name, "element_label": target_name,
            })

        return result
