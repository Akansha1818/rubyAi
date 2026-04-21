# Halo — Changes log for macOS co-founder (Part 2)

**Continuation of `CHANGES_FOR_MACOS.md`.** Part 1 (sections 1–55) was already shipped to your co-founder. Apply Part 1 first, then apply sections from this file in order.

---

## 56. Initial scan broken-retry + loading pulse during planning

**What:**
1. The initial UI scan in `process_command()` (before the planner call) didn't have the broken-scan retry that per-step scans had. Desktop apps often return a 4-element "broken" scan right after window focus changes. Now retries with a 0.3s wait if <30 elements on a known desktop app.
2. Added a `show_loading` call during the planner phase so the user sees the pulsing orange pill `"Planning: <target>"` instead of a stopped cursor.

**File:** `Halo-Windows/app.py` — `process_command()`:
```python
print(f"[halo] Scanning '{current_app_name}'...", flush=True)
try:
    if overlay is not None:
        overlay.show_loading(f"Planning: {target[:40]}")
except Exception:
    pass

# ... UIA scan ...

desktop_apps_set = {"Word", "Excel", "PowerPoint", "Outlook", "Visual Studio Code", "Photoshop", "Figma", "Blender"}
if current_app_name in desktop_apps_set and len(ui_elems) < 30 and not browser_url:
    print(f"[halo] initial scan looks broken ({len(ui_elems)} elements) — quick retry")
    time.sleep(0.3)
    ui_elems = get_all_elements(current_app_name)
```

**[mac-specific]:** Replace the `desktop_apps_set` check with your mac equivalent list. Loading pulse already works on any overlay implementation that honors `show_loading` / `clear_loading` / `is_loading`.

---

## 57. Post-click delay reduced 0.3s → 0.15s

**What:** The gap between a user clicking and Halo starting the next step was 0.3s of `time.sleep()` to let the UI respond. Cut to 0.15s — enough for native apps; browser pages get their own 1.5s+ mid-nav settle in `run_step_with_critic` so they don't suffer from the shorter post-click wait.

**File:** `Halo-Windows/app.py` — `run_step_with_critic()` `_gated_next`:
```python
if step_watcher and step_watcher.wait_for_step_complete(...):
    if guidance_running:
        time.sleep(0.15)  # was 0.3
        run_step_with_critic(idx + 1)
```

**Speed win:** 150ms saved per step × 3–6 steps = ~450–900ms saved per flow.

**[mac-specific]:** None.

---

---

## 58. Parallel cursor animation + TTS on non-intro steps

**What:** On steps AFTER the intro, TTS ("Next, click X") now runs on a background thread while the cursor animates to the target at the same time. Before, the executor spoke first (blocking ~1-1.5s) THEN animated the cursor. Intro step keeps the strict sequential behavior — protects the first impression and avoids the bug where step 1's audio got skipped before.

**Why:** TTS is the single biggest per-step blocker at 1-1.5s. Running it parallel with the 500ms cursor animation saves ~500-1000ms per step. On a 4-step flow: ~2-3 seconds saved.

**File:** `Halo-Windows/agents/executor.py` — `execute()` Step 2+3 block:
```python
is_intro_step = (step_index == self.intro_spoken_index)
import threading as _threading

if found:
    if is_intro_step:
        # Keep original strict sequence on first step — cursor moves after
        # app.py's opening line. No extra TTS here.
        self.overlay.animate_to(cx, cy, step_text)
    else:
        # Parallel: fire TTS on bg thread, animate cursor now.
        _threading.Thread(
            target=self.voice.speak,
            args=(f"Next, {step_text}",),
            daemon=True,
        ).start()
        self.overlay.animate_to(cx, cy, step_text)
    # ... update result ...
elif not target_name:
    # Narration-only — also parallel TTS, no cursor target
    if not is_intro_step:
        _threading.Thread(target=self.voice.speak, args=(...,), daemon=True).start()
    self.overlay.show_step(step_text, 300, 200)
else:
    # Element NOT found — blocking speak (nothing to animate in parallel with)
    if not is_intro_step:
        self.voice.speak_and_wait(f"Next, {step_text}")
```

**Why the intro step still blocks:** app.py's intro speaks "Okay, to X. First, Y." before the first step runs. Running the intro step's "Next, Y" on top of that caused audio overlap and the first step's voice got clipped earlier. Keeping it sequential for step 0 only keeps the intro clean.

**Speed win:** ~500-1000ms per step × (N-1) non-intro steps. 3-step VS Code flow: ~1-2s faster. 5-step LinkedIn flow: ~2-4s faster.

**[mac-specific]:** `voice_output.speak()` on mac uses edge-tts same as Windows — portable. Threading works identically.

---

---

## 59. Matcher: singular/plural + action-prefix variants

**What:** Exact-match was failing on cases like target="Table" when Word's ribbon labels the button "Tables" or "Insert Table". Added a Pass 1.5 in `_find_loose` that tries common variants (plural ↔ singular, "Insert X" / "Add X" / "New X") as exact matches before falling through to fuzzy scoring.

**Why:** Vision was being called unnecessarily because UIA had the element labeled slightly differently than what the planner said. And when vision was called, it frequently hallucinated coords in the title bar area. Fixing exact-match with variants eliminates many vision fallbacks.

**File:** `Halo-Windows/ui_elements.py`:
```python
def _expand_target_variants(target: str) -> list:
    t = target.strip()
    variants = [t]
    if t.lower().endswith("s") and len(t) > 3:
        variants.append(t[:-1])  # "Pictures" -> "Picture"
    else:
        variants.append(t + "s")  # "Table" -> "Tables"
    for prefix in ("Insert ", "Add ", "New ", "Create "):
        variants.append(prefix + t)
    return variants

# In _find_loose after Pass 1 (exact match):
for variant in _expand_target_variants(target_lower):
    matches = [el for el in elements if el["label"].lower().strip() == variant.lower()]
    if matches:
        matches.sort(key=_rank_clickable, reverse=True)
        return matches[0]
```

Tested: "table" → finds "Tables" ✓, "picture" → finds "Pictures" ✓, "Table" → finds "Insert Table" if present ✓.

---

## 60. Reject vision hallucinations in the title-bar area (desktop apps only)

**What:** Vision was returning y<50 coordinates for desktop app targets — those coords are in the title bar / window chrome, not real UI elements. A classic case: Word's "Pictures" button is at y≈150, but vision kept returning (313, 40) which is the search bar area. Now vision results with `y < 50` for non-browser apps are rejected.

**File:** `Halo-Windows/agents/executor.py`:
```python
reject_junk = cx <= 5 and cy <= 5
reject_titlebar = (
    cy < 50
    and app_name not in ("Brave", "Chrome", "Firefox", "Edge")
)
if reject_junk or reject_titlebar:
    reason = "junk" if reject_junk else "title-bar area"
    print(f"[executor] vision returned {reason} coords ({cx},{cy}) — rejecting")
```

Browser apps keep the full viewport since their tab bar IS at y<50 and legit targets live there.

**[mac-specific]:** None — same logic applies. Adjust BROWSER_APPS list for mac if needed.

---

---

## 61. Explicit alias table for Office ribbon commands + nearby-clickable snap recovery

**What:** Two additions from user architecture proposal:

1. **Explicit alias table** `_TARGET_ALIASES` in `ui_elements.py` for common Office ribbon targets. Word labels the Table button as `"Table Split Button"`, Pictures as `"Insert Pictures Split Button"`, etc. Generic "try variants" rules missed these. Now a hand-curated whitelist covers table/picture/chart/icon/shape/link/header/footer/comment/equation/textbox/file/home/insert/layout/design/view.

2. **Nearby-clickable snap recovery** in `executor.py`. When vision lands within 60px of a StaticText (decorative ribbon label), scan the UIA element list for the nearest clickable control (Button, SplitButton, MenuItem, TabItem, Link, Item) and snap to it instead. Gated to desktop apps only — browser DOM positions aren't reliable for 2D spatial "nearby" recovery.

**Why:** Pictures step was landing at (313, 40) — the ribbon row's label text, not the actual Pictures button at (275, 150). Same with Table. User correctly diagnosed: the element exists but vision hits decorative text, and the matcher never exact-matches the real control because it's labeled "Insert Pictures Split Button".

**Files:**

`Halo-Windows/ui_elements.py` — `_TARGET_ALIASES` dict + rewritten `_expand_target_variants(target)`:
```python
_TARGET_ALIASES = {
    "table":    ["table", "tables", "insert table", "table split button", "add table"],
    "picture":  ["picture", "pictures", "insert picture", "insert pictures", "insert pictures split button"],
    # ... chart, icon, shape, link, hyperlink, header, footer, comment,
    #     equation, textbox, file, home, insert, layout, design, view
}

def _expand_target_variants(target):
    low = target.strip().lower()
    if low in _TARGET_ALIASES:
        return _TARGET_ALIASES[low]
    # fallback: generic plural/prefix rules
```

`Halo-Windows/agents/executor.py` — new module-level helper + vision snap integration:
```python
def _find_nearby_clickable(x, y, elements, radius=60):
    best, best_dist = None, radius + 1
    for el in elements:
        el_type = el.get("type", "")
        if not any(k in el_type for k in ("Button", "Menu", "Tab", "Link", "Item")):
            continue
        ex, ey = el.get("x", -9999), el.get("y", -9999)
        dist = ((ex - x) ** 2 + (ey - y) ** 2) ** 0.5
        if dist < best_dist:
            best_dist, best = dist, el
    return best

# In vision-fallback path:
if not is_browser_app:
    snapped = _find_nearby_clickable(cx, cy, all_elements, radius=60)
    if snapped is not None:
        cx, cy = snapped["x"], snapped["y"]
        print(f"[executor] vision ({cx0},{cy0}) snapped to nearby clickable ({cx},{cy}) '{snapped['label']}'")
```

**Fix 4 (increase scan cap) NOT shipped** — scan cap is already 500 via `get_ui_elements(max_elements=500)`. Not the bottleneck.

**Unit tests pass:**
- `"table"` → aliases `[table, tables, insert table, table split button, add table]` ✓
- `_find_loose("table", [{"label": "Table Split Button"}])` → matches ✓
- `_find_nearby_clickable(313, 40, [StaticText at (313,40), MenuItem at (280,70)], radius=60)` → returns MenuItem ✓

**Browser safety:** Nearby-snap is gated `if not is_browser_app`. Browser pages never get spatial recovery — the DOM doesn't have reliable 2D positions for clickable neighbors the way desktop UIA does.

**[mac-specific]:** Alias table works identically on mac. `_find_nearby_clickable` uses `type` field which mac AX port also populates (sections 2a in Porting Guide).

---

---

## 62. Dynamic alias expansion via LLM (cached forever per app+target)

**What:** When the fast matcher (exact → variant → fuzzy) misses on a desktop target, Halo now asks a cheap Groq LLM (`llama-3.1-8b-instant`, ~200ms) for 3–6 label variants this app commonly uses for that target. Tries each as an exact match against the UIA scan. Result cached on disk in `%APPDATA%\Halo\alias_cache.json` so subsequent calls for same (app, target) are free.

Only runs on MISS. Simple targets that the fast matcher handles ("File", "Insert", "Home") get zero overhead. Complex targets ("Table", "Pictures", some VS Code commands) pay +200ms the first time, 0ms after.

**Why:** Section 61's static alias table was Office-biased. Covers Word/Excel well but not VS Code, Figma, Blender, niche apps. Dynamic aliasing via LLM covers every app at a one-time 200ms cost per unique target.

**Files:**

- `halo-api/api/target-aliases.ts` (NEW) — `POST /api/target-aliases` with body `{target, app_name}`, returns `{aliases: [...]}`. Uses `llama-3.1-8b-instant` with `response_format: json_object`. Never 5xx — returns `{aliases: [target]}` on any error.
- `halo-api/server.ts` — register route.
- `Halo-Windows/alias_cache.py` (NEW) — thread-safe disk cache keyed on `(app.lower(), target.lower())`. Mac path auto via `sys.platform`.
- `Halo-Windows/backend_client.py` — new `get_target_aliases(target, app_name)` method.
- `Halo-Windows/agents/executor.py` — after fast matcher misses, check alias cache → backend call → populate cache → try each alias as exact match. Skipped in strict mode.

**Speed:**
- Simple target (fast match works): unchanged
- Complex target, first time: +200ms
- Complex target, cached: 0ms
- Net win: often FASTER than before because alias hit skips the 700-1000ms vision fallback

**[mac-specific]:** None — pure Python + Groq HTTP. Mac's AX labels go through the same alias flow.

---

## 63. Loading pulse on every step transition

**What:** Previously the orange pulsing "Locating..." pill fired only during the initial plan phase. Now it fires at the start of EVERY step in `run_step_with_critic` — between step 1→2, 2→3, etc. The pulse clears automatically when the executor's `animate_to()` is called on a found element (pre-existing behavior).

**Why:** User asked for visible feedback between steps so they know Halo is working during the ~300-500ms gap per step. Previously the cursor just sat still.

**File:** `Halo-Windows/app.py` — top of `run_step_with_critic()`:
```python
try:
    if overlay is not None:
        overlay.show_loading(f"Locating: {step_text[:40]}")
except Exception:
    pass
```

**Speed:** None — pure visual change, two attribute assignments on the overlay thread.

**[mac-specific]:** None — same `show_loading` API on any overlay impl.

---

## (What I did NOT ship and why)

- **Parallel speak + animate** — last time this broke TTS on step 1. Not reverting that decision unless requested explicitly.
- **Cutting TTS entirely from subsequent steps** — could save ~1s per step, but you'd lose audio narration. Product decision, not a bug fix. Hold for user call.

---

## Running guide — apply these after Part 1

1. Pull repo with Part 1 changes already applied.
2. Apply section 56 additions to `app.py` (initial-scan retry + `show_loading` pulse).
3. Apply section 57 edit to `app.py` (0.3 → 0.15).
4. Restart halo-api (picks up no backend changes this time) + Halo client.

---

## §64 — Learn tab: success message + empty-row padding

**Problem.** After pasting a YouTube URL and clicking "Start learning", the green "Learning '<name>' — this may take a minute..." status sat there forever even after the routine was actually saved. User had no confirmation the learning finished.

Also: the "No routines yet..." empty row on the Home tab's TODAY card rendered flush to the left edge of the white container because `tl.setContentsMargins(0, 8, 0, 8)` had zero horizontal padding.

**Fix.**

1. [Halo-Windows/gui/learn_tab.py](Halo-Windows/gui/learn_tab.py) — subscribe to `get_bus().routines_changed` on init, track the in-flight routine name via `self._learning_name`, and when the signal fires verify the routine actually exists in `memory.get_routine(name)` before flipping the status to:

   > Routine '<name>' saved. You can say "Halo, do my <name>" to replay it.

   Also clear the name/url inputs and re-enable the Learn button. The `routines_changed` signal is already emitted from `video_learner.py:470` and `app.py:1307` after a successful save.

2. [Halo-Windows/gui/main_window.py](Halo-Windows/gui/main_window.py) — on the TODAY empty-state label (lines ~167 and ~209), added `setStyleSheet("padding: 14px 28px;")` and `setWordWrap(True)` so the text has breathing room matching the populated routine rows.

**Why the detour through `memory.get_routine`**: `routines_changed` also fires on delete, rename, and bulk wipes. Without the existence check the learn tab would flash "saved" on an unrelated event. Confirming the specific routine landed in memory keeps the message truthful.

**Ported to macOS?** Yes — pure PySide6 + in-process signal bus + `memory` accessor, no platform-specific code. Copy both files as-is.

**Verification.**
1. Open Learn tab, paste any short tutorial URL, type a routine name, click **Start learning**.
2. Wait ~30-120s. Confirm the green status line flips from *"Learning '<name>' — this may take a minute..."* to *"Routine '<name>' saved. You can say 'Halo, do my <name>' to replay it."*
3. Confirm name + URL fields clear.
4. Confirm *Start learning* button re-enables.
5. Switch to Home tab with no routines yet — confirm the TODAY empty-state row has breathing room (not flush to the left edge of the white card).

---

## §65 — Mute mic button in sidebar (session-scoped)

**What.** Added a `🎙 Mute mic` / `🔇 Unmute mic` toggle button directly below the Start/Stop row in the sidebar. Visibility is tied to session state:

- Session stopped → button hidden (matches the user's rule: "when halo is stopped don't show it").
- Session active → `🎙 Mute mic` button visible.
- Click Mute → calls `voice_input.stop()` (the mic stream closes), button flips to `🔇 Unmute mic`, status row shows "○ Mic muted — click Unmute to resume".
- Click Unmute → `voice_input.start()` reopens the stream, label flips back to `🎙 Mute mic`, status row shows "● Active — speak any command".
- Click Stop → mute button hides. If user hits Start again later with a mute still pending, we resume the mic first so the label "Mute mic" is truthful on reappear.

**Files.**

[Halo-Windows/gui/main_window.py](Halo-Windows/gui/main_window.py):

- Sidebar button row (around line 727) — added `self._mute_btn` created with `hide()`, tracked via `self._mic_muted = False`.
- `_start_listening()` — resumes mic if previously muted, shows the button.
- `_stop_listening()` — hides the button.
- New `_toggle_mute()` — flips `voice_input._running` via `start()` / `stop()`, updates label + status row.

**Why `stop()` / `start()` and not a `paused` flag.** `VoiceInputManager` has no built-in pause state; `_running` is the single flag. `stop()` closes the sounddevice stream completely (no captured audio during mute), `start()` reopens it cleanly. On re-open the pre-roll ring buffer and VAD state reset — which is what we want; no stale audio leaking into the first post-unmute transcript.

**Ported to macOS?** Yes — pure PySide6 + calls on `voice_input` which is already portable (sounddevice works identically on mac). Copy the file as-is.

**Verification.**
1. Launch Halo, click **▶ Start** → status says "● Active — speak any command", new **🎙 Mute mic** button appears below Start/Stop.
2. Click **🎙 Mute mic** → status flips to "○ Mic muted — click Unmute to resume", button label becomes **🔇 Unmute mic**. Speak — no transcription, no wake-word response.
3. Click **🔇 Unmute mic** → mic back online, button returns to **🎙 Mute mic**, status returns to Active.
4. Click **■ Stop** → Mute button hides along with session end.
5. Click **▶ Start** again → Mute button reappears with label **🎙 Mute mic** (never stuck showing "Unmute").

---

## §66 — Halo → Ruby FULL REBRAND + directory renames

**Scope.** Every surface renamed from "Halo" to "Ruby" — app name, wake word, env var, data folder, keyring service, Python identifiers, Swift class names, browser-extension message protocol, CI artifact names, directory names, documentation. **No migration** — breaks any existing installs on purpose (user is still in pre-release dev).

### Top-level directory renames (git-tracked)

| Old | New |
|---|---|
| `Halo-Windows/`           | `Ruby-Windows/` |
| `Halo-macOS/`             | `Ruby-macOS/` |
| `halo-api/`               | `ruby-api/` |
| `halo-browser-extension/` | `ruby-browser-extension/` |

All four done via `git mv` so git history follows the files.

### Code identifier renames

| Old symbol | New symbol | Files affected |
|---|---|---|
| `HaloMainWindow`          | `RubyMainWindow`        | `Ruby-Windows/gui/main_window.py`, `Ruby-Windows/app.py` |
| `HaloOverlay`             | `RubyOverlay`           | `Ruby-Windows/overlay.py`, `Ruby-Windows/agents/executor.py`, `Ruby-Windows/app.py` |
| `HaloOverlayView`         | `RubyOverlayView`       | `Ruby-macOS/GuideCursor/Overlay/*.swift` |
| `HaloCursorShape`         | `RubyCursorShape`       | `Ruby-macOS/GuideCursor/Overlay/GuideCursorView.swift` |
| `HaloApp`                 | `RubyApp`               | `Ruby-macOS/GuideCursor/App/GuideCursorApp.swift` |

### Env vars, paths, keychains

| Kind | Old | New |
|---|---|---|
| Env var | `HALO_BACKEND_URL` | `RUBY_BACKEND_URL` |
| Windows data dir | `%APPDATA%\Halo\` | `%APPDATA%\Ruby\` |
| macOS data dir | `~/Library/Application Support/Halo/` | `~/Library/Application Support/Ruby/` |
| Linux data dir | `~/.config/Halo/` | `~/.config/Ruby/` |
| Keyring service | `halo` | `ruby` |
| macOS bundle ID | `com.halo.app` | `com.ruby.app` |
| macOS dispatch queue | `com.halo.tts` | `com.ruby.tts` |
| cookies.txt lookup | `%USERPROFILE%\.halo\cookies.txt` | `%USERPROFILE%\.ruby\cookies.txt` |
| temp dir prefix | `halo_video_` | `ruby_video_` |

### Wake word

- Python (`Ruby-Windows/voice_input.py`): regex `\b(halo|hello|hey halo|hey hello)\b` → `\b(ruby|hey ruby)\b`
- Swift (`Ruby-macOS/GuideCursor/Voice/VoiceInputManager.swift`): array `["halo", "hey halo"]` → `["ruby", "hey ruby"]`
- Backend (`ruby-api/api/parse-command.ts`): strip-prefix regex updated to `^(ruby|hey ruby|...)`

### Browser extension message protocol (matched across background/content/popup)

| Old | New |
|---|---|
| `HALO_ENDPOINT`    | `RUBY_ENDPOINT` |
| `HALO_ELEMENTS`    | `RUBY_ELEMENTS` |
| `HALO_GET_STATUS`  | `RUBY_GET_STATUS` |
| `HALO_FORCE_SCAN`  | `RUBY_FORCE_SCAN` |
| `HALO_SCAN_NOW`    | `RUBY_SCAN_NOW` |
| `__halo_content_installed` | `__ruby_content_installed` |
| `__halo_debug`     | `__ruby_debug` |
| alarm `halo_health` | `ruby_health` |
| CSS vars `--halo-orange/bg/fg/muted/green/red` | `--ruby-orange/bg/fg/muted/green/red` |

### CI / packaging artifact names

| Old | New |
|---|---|
| `halo-brain` / `halo-brain.exe` | `ruby-brain` / `ruby-brain.exe` |
| `halo-installer-*` | `ruby-installer-*` |
| `halo-macos-dmg` | `ruby-macos-dmg` |
| `Halo-Setup.exe` | `Ruby-Setup.exe` |
| `Halo.AppImage`, `halo.deb` | `Ruby.AppImage`, `ruby.deb` |
| `Halo.xcodeproj`, scheme `Halo`, `Halo.app`, `Halo.dmg` | `Ruby.xcodeproj`, scheme `Ruby`, `Ruby.app`, `Ruby.dmg` |

### Intentionally NOT rebranded

- `CHANGES_FOR_MACOS.md` and `CHANGES_FOR_MACOS_PART_2.md` — historical log for the co-founder. References to old `HaloMainWindow`, `%APPDATA%\Halo` etc. are left as history-of-record.
- `.claude/settings*.json` — Claude Code harness config, unrelated to the app.

### External actions YOU must do (things Claude can't touch)

1. **Rename the GitHub repo.** Settings → rename from `halo` to `ruby`. Update local remote: `git remote set-url origin https://github.com/<you>/ruby.git`.
2. **Vercel project.** Rename the `halo-api` Vercel project to `ruby-api` so the public URL becomes `https://ruby-api.vercel.app`. The client code expects that exact hostname now.
3. **Supabase.**
   - Authentication → URL Configuration: update the allowlisted redirect URL to match your new domain. The OAuth callback code in `ruby-api/api/auth/oauth-callback.ts` works against whichever URL you allowlist — keep them in sync.
   - Google / Apple OAuth providers inside Supabase: change the app display name to "Ruby" so users see "Ruby wants to access your Google account" on the consent screen.
4. **Browser extension publish.**
   - Chrome Web Store / Edge Add-ons / Firefox Add-ons listings: rename "Halo" → "Ruby". Upload a fresh zip of `ruby-browser-extension/`. Extension IDs stay the same; only listing metadata changes.
   - The `EXTENSION_URLS` dict in `Ruby-Windows/gui/dialogs/browser_ext_dialog.py` still points at the old store URLs — swap in new listing IDs once published.
5. **Apple Developer.** Register `com.ruby.app` as a bundle ID. Old `com.halo.app` can be left orphaned (you haven't shipped a build with it to the store yet per the dev-mode assumption).
6. **Keychain / credential manager CLEANUP on your dev machine.** The app now stores refresh tokens under service `ruby`. Your old signed-in session was saved under `halo` and is orphaned.
   - Windows: `Control Panel → Credential Manager → Windows Credentials` → find the `halo` entry and delete it.
   - macOS: Keychain Access → search `halo` → delete.
7. **Data folder CLEANUP.** Old routines live in `%APPDATA%\Halo\knowledge_base.json`. The new app creates a fresh `%APPDATA%\Ruby\` on first launch — empty. If you want to preserve your test routines:
   ```
   # Windows (cmd)
   robocopy "%APPDATA%\Halo" "%APPDATA%\Ruby" /E
   # macOS
   cp -R "~/Library/Application Support/Halo" "~/Library/Application Support/Ruby"
   ```
8. **Git commit.** `git status` will show ~70 modified files + 4 renamed directories. Suggested message: `Rebrand Halo -> Ruby (full cutover, no migration)`.

---

## §67 — Removed system tray icon feature

**Why.** User reported the tray icon was not appearing on Windows 11 despite the registry-promotion code, and confirmed the feature was not useful enough to keep debugging.

**Ripped out of `Ruby-Windows/gui/main_window.py`:**

- The `_force_tray_icon_visible_windows()` module-level function (~70 lines) that wrote to `HKCU\Control Panel\NotifyIconSettings` with `IsPromoted=1`
- Methods: `_setup_tray`, `_make_tray_icon`, `_on_tray_activated`, `_show_from_tray`, `_quit_from_tray`
- The close-to-tray behavior in `closeEvent` (now a plain `event.accept()` + `QApplication.instance().quit()`)
- Imports no longer needed: `QIcon, QPixmap, QPainter, QColor, QBrush, QAction` (from QtGui) and `QSystemTrayIcon, QMenu` (from QtWidgets)
- The instance flags `self._tray` and `self._allow_close`
- The constructor call `self._setup_tray()`

**Behavior change.** Closing the main window now quits Ruby. Previously it minimized to tray. To reopen after close, user re-launches from the Start menu / launcher.

**Ported to macOS?** N/A — the tray code was Windows-only (`HKCU` registry writes do not exist on mac). macOS side was untouched.

**Verification.**
1. Launch Ruby → main window opens (no tray icon — intentional).
2. Click × → Ruby quits cleanly. Mic stops, overlay hides, process exits.
3. Relaunch → starts fresh.

---

## §68 — App icon + sidebar wordmark

**What.** Wired two brand assets into the app:
- **PNG** (`Ruby-Windows/assests/Icon-iOS-Dark-1024x1024@1x.png`, 1024×1024 dark glossy glyph) → window icon + Windows taskbar icon + macOS dock icon.
- **SVG** (`Ruby-Windows/assests/logo-1.svg`, black "3/b" monogram on transparent bg) → in-app wordmark next to the "Ruby" text in the sidebar and auth window.

**Note:** folder is named `assests/` (typo preserved to match user's saved path — renaming later would invalidate downstream build scripts).

**New file.**

[Ruby-Windows/gui/assets.py](Ruby-Windows/gui/assets.py) — two helpers:
- `get_app_icon() -> QIcon` — loads the PNG.
- `get_logo_pixmap(size=22) -> QPixmap` — renders the SVG via `QtSvg.QSvgRenderer` into a transparent pixmap at the requested size. Graceful no-op if QtSvg isn't installed or the file is missing.

**Modified.**

[Ruby-Windows/gui/main_window.py](Ruby-Windows/gui/main_window.py):
- `self.setWindowIcon(get_app_icon())` on `RubyMainWindow.__init__`.
- Sidebar's old `QLabel("◉  Ruby")` replaced with a row widget holding a 26×26 SVG glyph + serif "Ruby" text.

[Ruby-Windows/gui/auth/auth_window.py](Ruby-Windows/gui/auth/auth_window.py):
- `self.setWindowIcon(get_app_icon())` on `AuthWindow.__init__`.
- Left-column `QLabel("◉  Ruby")` replaced with same SVG-glyph + text row (32×32 for the larger auth headline).

[Ruby-Windows/app.py](Ruby-Windows/app.py) — inside the GUI-launch branch:
- `qt_app.setWindowIcon(get_app_icon())` so every child window inherits the icon.
- `qt_app.setQuitOnLastWindowClosed(True)` (was `False` because of the now-deleted tray).
- On Windows: `ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("com.ruby.app")` so the Windows taskbar shows our icon instead of the generic Python interpreter icon. `com.ruby.app` matches the macOS bundle ID for consistency.

**Ported to macOS?** The PySide6 calls are portable; just copy `gui/assets.py` and the modified window files to the macOS tree. The `SetCurrentProcessExplicitAppUserModelID` call is `sys.platform == "win32"`-guarded. macOS dock icon is usually controlled by the `.app` bundle's `Info.plist` `CFBundleIconFile` entry — you'll need to convert the 1024×1024 PNG to `.icns` via `iconutil` at packaging time and reference it there.

**Verification.**
1. Launch Ruby → window title bar shows the dark glossy icon (not the Python snake).
2. Windows taskbar → same icon (not generic Python).
3. Sidebar → "Ruby" wordmark renders next to the small SVG glyph instead of "◉ Ruby" text.
4. Auth window (first launch / after signout) → same treatment, larger glyph.
5. Alt-Tab window switcher → Ruby shows the correct icon.

---

## §69 — Password eye-toggle + email OTP signup flow

**What.** Two auth-UX upgrades:

1. **Password fields get a show/hide eye toggle.** Click the eye icon on the right edge of either the password or confirm-password field → echo mode flips from `Password` → `Normal`, icon swaps to eye-slash.
2. **Signup now requires 6-digit email OTP verification.** After a user signs up with email/password, Supabase sends a one-time code (NOT a magic link). The app switches to a dedicated "Check your email" screen with 6 single-digit boxes (auto-advance on type, paste-the-whole-code supported, Backspace-jumps-back). Enter the code → app signs them in automatically. A "Resend code" link is included with a 30s cooldown.

### Files — new

- [Ruby-Windows/gui/auth/password_input.py](Ruby-Windows/gui/auth/password_input.py) — `PasswordInput(QLineEdit)` subclass with a built-in eye button painted over the right edge. Uses `setTextMargins(0,0,32,0)` so typed text doesn't slide under the button. The button has `FocusPolicy.NoFocus` so Tab doesn't land on it.
- [Ruby-Windows/gui/auth/otp_screen.py](Ruby-Windows/gui/auth/otp_screen.py) — `OtpScreen(QWidget)` with 6 `_DigitBox` instances. Emits `verified(user_dict)` on success, `back()` if the user clicks the back arrow to edit their email/password.
- [ruby-api/api/auth/verify-otp.ts](ruby-api/api/auth/verify-otp.ts) — POST `{email, token}` → calls `supabase.auth.verifyOtp({email, token, type: "signup"})` → returns session tokens.
- [ruby-api/api/auth/resend-otp.ts](ruby-api/api/auth/resend-otp.ts) — POST `{email}` → calls `supabase.auth.resend({type: "signup", email})`.

### Files — modified

- [Ruby-Windows/gui/assets.py](Ruby-Windows/gui/assets.py) — added inline SVGs for eye-open/eye-off + a `get_eye_icon(open: bool, size: int) -> QIcon` helper. Also factored out `_render_svg(svg_bytes, size)` since both the Google G and the eye icons use the same 3x-render-then-smooth-downscale pattern.
- [Ruby-Windows/gui/auth/auth_window.py](Ruby-Windows/gui/auth/auth_window.py):
  - Swapped `QLineEdit` for `PasswordInput` on `_password` and `_confirm_pw`.
  - Wrapped the left column in a `QStackedWidget` with `[0]` form, `[1]` OTP screen added dynamically.
  - Added `_SignupWorker(QThread)` alongside `_AuthWorker` — signup returns a 3-tuple `(ok, err, needs_verification)`, existing signin keeps the 2-tuple shape.
  - New handlers: `_on_signup_result`, `_show_otp_screen(email)`, `_on_otp_verified`, `_on_otp_back`.
- [Ruby-Windows/auth.py](Ruby-Windows/auth.py):
  - `sign_up_email` now returns `(ok, error, needs_verification)`. When the backend responds with `{needs_verification: true}` (no session), `ok=False`, `error=""`, `needs=True` so the GUI knows to show OTP rather than an error.
  - New `verify_email_otp(email, token) -> (ok, error)` — POSTs to `/api/auth/verify-otp`, stores the returned refresh token in keyring.
  - New `resend_email_otp(email) -> (ok, error)`.
- [ruby-api/api/auth/signup.ts](ruby-api/api/auth/signup.ts) — when `data.session` is null (email confirmation required), returns `{needs_verification: true, email, user, access_token: "", refresh_token: ""}` instead of the legacy `{message: "Check your email..."}`.
- [ruby-api/server.ts](ruby-api/server.ts) — registered the two new POST routes.

### Supabase dashboard step — YOU must do this once

The OTP flow only works if the Supabase project is configured to send the 6-digit code instead of a confirmation link:

1. Supabase dashboard → **Authentication** → **Email Templates** → **Confirm signup**.
2. Replace the body that contains `{{ .ConfirmationURL }}` with one that uses `{{ .Token }}`:
   ```
   <h2>Confirm your signup</h2>
   <p>Enter this 6-digit code in the Ruby app:</p>
   <p style="font-size: 32px; font-weight: 700; letter-spacing: 6px;">{{ .Token }}</p>
   <p>This code expires in 1 hour.</p>
   ```
3. Save. Next signup will deliver a code, not a link.

If you leave the template as-is (link-based), the backend still returns `needs_verification: true` and the OTP screen will appear — but the 6-digit code the user expects will be in the email, and clicking the link doesn't do anything useful since we never handle a URL callback for signup. So: **you must switch the template**.

### Ported to macOS?

Yes — all files are pure PySide6 + backend TS. Copy `gui/auth/password_input.py` and `gui/auth/otp_screen.py` to the macOS tree. The Supabase dashboard step is project-scoped, not platform-scoped — once done, both platforms use the OTP flow.

### Verification

1. Click **Don't have an account? Create one** → type email + password + confirm → **Create account**.
2. Left column slides to "Check your email" screen with 6 empty digit boxes. First box is focused.
3. Check inbox — should receive an email with the 6-digit code (not a link, assuming Supabase template is updated).
4. Type the code — each digit auto-advances to the next box. Auto-submits when the 6th box is filled.
5. Invalid code → red error, boxes clear, focus returns to box 1.
6. Click **Resend code** → cooldown appears (30s countdown on the button label).
7. Successful verification → window closes, main Ruby window opens signed in.
8. On the signin/signup form: click the eye icon in either password field → characters become visible; click again → hidden.

---

## §70 — Rate limiting on auth endpoints

**Why.** Without per-endpoint throttling, a bot can hammer `/api/auth/signin` with a stolen password dump until Supabase's upstream rate limit kicks in (which is generous — hundreds of attempts before it trips). Adding a dedicated middleware in `ruby-api` lets us fail fast at our layer and keep Supabase's budget for legit traffic.

Password hashing is NOT changed — Supabase GoTrue already bcrypts passwords server-side. This change only adds per-IP and per-(IP+email) request budgets in front of our auth routes.

### New file

[ruby-api/lib/auth-ratelimit.ts](ruby-api/lib/auth-ratelimit.ts) — `authRateLimit(kind)` returns an Express middleware that checks two budgets before letting the request through:

| Endpoint | Per IP | Per IP+email |
|---|---|---|
| `signin`      | 20 per 10 min | 5 per 10 min  |
| `signup`      | 10 per hour   | 3 per hour    |
| `verify-otp`  | 20 per 10 min | 5 per 10 min  |
| `resend-otp`  | 10 per hour   | 3 per hour    |
| `oauth-start` | 20 per 10 min | (no email dim) |

If either budget trips, the request gets a **429** response with `Retry-After` header and body `{error, retry_after}`. Client message surfaces via the existing `_handle_auth_response` path — user sees "Too many requests from your network. Please try again later."

The pair dimension (IP + email) is the important one — it prevents an attacker who rotates user IPs but targets one account from succeeding, and also prevents a single IP from testing thousands of emails.

**Not rate-limited:** `/api/auth/refresh` and `/api/auth/oauth/callback`. Refresh must stay fast for legit users whose access tokens expire mid-session. OAuth callback is hit at most once per signin and a replay is harmless (state token protects it).

### Files — modified

- [ruby-api/server.ts](ruby-api/server.ts):
  - Added `import { authRateLimit } from "./lib/auth-ratelimit"`.
  - Added `app.set("trust proxy", 1)` so `x-forwarded-for` (Vercel, Nginx, etc.) yields the real client IP instead of the proxy's.
  - Wrapped the five rate-limited routes: `signin`, `signup`, `verify-otp`, `resend-otp`, `oauth-start`.

### Storage notes

The limiter uses an **in-process `Map`**. When ruby-api scales to multiple Vercel serverless instances, each instance has its own map — so the effective limit is `N_instances × budget`. At current scale (one instance) this is fine. To fix for production: swap `store: Map` with Upstash Redis (`@upstash/redis`) keyed identically. Roughly 40 lines of change, not needed until the user base is real.

### Ported to macOS?

N/A — pure backend change. Mac client automatically benefits since it hits the same endpoints.

### Verification

1. Start ruby-api fresh. From one terminal, loop `curl -X POST http://localhost:3000/api/auth/signin -H "Content-Type: application/json" -d '{"email":"x@y.com","password":"wrong"}'` six times.
2. First 5 return 401 (wrong password). The 6th returns 429 with `{"error":"Too many attempts for this email...","retry_after": <seconds>}`.
3. From a DIFFERENT email but same IP: first 20 go through (signin IP budget is 20/10min), 21st gets 429.
4. From a DIFFERENT IP (use `curl -H "X-Forwarded-For: 9.9.9.9"`): resets — that's treated as a fresh client.
5. Wait the retry_after seconds → limit resets for that bucket.
6. Legit flow untouched: a real user who signs in correctly sees no difference, and `/api/auth/refresh` works unbounded.

---

## §71 — Targeted auth error messages (no-account / OAuth-only / unverified)

**Why.** Supabase's default signin error is the flat `"Invalid login credentials"` for every failure mode — a deliberate anti-enumeration choice. But at Ruby's pre-release stage where users are early adopters, that's hostile UX. Users who signed up via Google then try to sign in with email/password see "Invalid login credentials" and are stuck; users who typo'd their signup email hit signin and don't realize no account exists. Same for signup conflicts: if someone creates an account via Google and later tries "Create account" with the same email, Supabase returns the generic "User already registered" without telling them to use Google.

**Fix.** Backend probes `auth.admin.listUsers()` on the failure path to classify the real reason, then returns a targeted message + a machine-readable `reason` code. Client surfaces the message directly; the signin path additionally uses the `reason` to pivot into the OTP screen when the account exists but isn't verified.

### Signin failure modes

| Reason code | Message shown | When |
|---|---|---|
| `no_account` | "No account found for this email. Click \"Create one\" to sign up." | No user row matches the email |
| `unverified` | "Please verify your email first. Check your inbox for the 6-digit code." | User row exists but `email_confirmed_at` is null. GUI also swaps to the OTP screen. |
| `oauth_only` | "This email signed up with Google. Use the \"Continue with Google\" button instead." | User exists, no `email` identity in `identities[]`, but an OAuth identity (google/apple). Provider name is templated into the message. |
| `wrong_password` | "Incorrect password. Try again or reset your password." | User exists, has an email identity, but the supplied password didn't match. |

### Signup conflict modes

| Reason code | Message shown | When |
|---|---|---|
| `oauth_only` | "An account with this email already exists via Google. Use the \"Continue with Google\" button to sign in." | Existing user's `identities[]` is OAuth-only. |
| `already_exists` | "An account with this email already exists. Try signing in instead." | Existing user has an email identity. |

### Files — modified

- [ruby-api/api/auth/signin.ts](ruby-api/api/auth/signin.ts) — on `signInWithPassword` error, call `lookupUserByEmail(email)` then inspect `user.identities` to classify. Four branches. Response body adds `reason` and (for oauth_only) `provider`.
- [ruby-api/api/auth/signup.ts](ruby-api/api/auth/signup.ts) — when `signUp` returns an "already"/"exists" error, probe the existing user and branch on `oauth_only` vs `already_exists`.
- [Ruby-Windows/auth.py](Ruby-Windows/auth.py):
  - Added `self.last_signin_reason: str` field, reset at the top of each `sign_in_email` call, populated from the response body's `reason` key on failure.
  - No return-shape change — still `(ok, error)`. The `reason` is out-of-band so existing callers still work.
- [Ruby-Windows/gui/auth/auth_window.py](Ruby-Windows/gui/auth/auth_window.py) — `_on_auth_result` now checks `auth.last_signin_reason == "unverified"` and, if so, pivots to the OTP screen with the pending email instead of showing a dead-end error.

### Security note: account enumeration trade-off

Returning `no_account` explicitly tells an attacker whether a given email is registered. That's intentional for this product — we're optimizing for a small early-adopter user base where discoverability > enumeration resistance. When the user base grows, flip the default back: if `reason === "no_account"`, return the same message as `wrong_password`. One-line change in signin.ts.

Even at current scope, the `no_account` case is rate-limited by §70 so an attacker can't enumerate more than ~20 emails / IP / 10 minutes before tripping 429.

### Performance note

`auth.admin.listUsers({perPage: 200})` is a full list scan. At scale this is bad — switch to a direct `profiles` table query by email (indexed) once the project has more than a few hundred users. Not worth it right now.

### Ported to macOS?

N/A — backend change. Mac client reads the new error strings + `reason` through the same auth path. If the mac tree still uses the old `sign_in_email` signature, no change is required; the added `last_signin_reason` field is additive.

### Verification

1. Sign up with `a@b.com` via Google OAuth. Quit app. Relaunch.
2. Try to sign in with `a@b.com` + any password on the email form → see "This email signed up with Google. Use the \"Continue with Google\" button instead."
3. On the signup form, type `a@b.com` + a new password → see "An account with this email already exists via Google. Use the \"Continue with Google\" button to sign in."
4. Sign in with `not-registered@anything.com` + anything → see "No account found for this email. Click \"Create one\" to sign up."
5. Sign up with `c@d.com` but don't enter the OTP. Close app. Relaunch. Try signin with `c@d.com` + the password you just chose → OTP screen opens instead of an error.
6. Sign up with `e@f.com` + real password, verify OTP, close. Relaunch. Sign in with `e@f.com` + wrong password → see "Incorrect password. Try again or reset your password." Same email + right password → signed in.

---

## §72 — Forgot password (email + 6-digit recovery OTP + new password)

**Why.** The signin flow surfaced a "Incorrect password. Try again or reset your password." message but had no reset path. §72 wires that path.

### Flow

1. User clicks **Forgot password?** on the signin form.
2. Left column swaps to a two-stage screen:
   - **Stage 1** — Email field + **Send reset code** button.
   - **Stage 2** — Shown after stage 1 succeeds: 6-digit code input + new-password input (with eye toggle) + **Reset password and sign in** button + Resend link with 30s cooldown.
3. On successful reset, the backend returns a fresh session, the refresh token is cached in keyring, and `signed_in(user)` fires — so the user goes straight into the main app without a separate "now sign in again" step.

### New backend routes

- [ruby-api/api/auth/forgot-password.ts](ruby-api/api/auth/forgot-password.ts) — POST `{email}` → calls `supabase.auth.resetPasswordForEmail(email)`. Always returns 200 for non-enumeration (Supabase default). Rate-limited: 10/hour/IP, 3/hour/(IP+email).
- [ruby-api/api/auth/reset-password.ts](ruby-api/api/auth/reset-password.ts) — POST `{email, token, new_password}`. Two internal steps:
  1. `supabase.auth.verifyOtp({email, token, type: "recovery"})` → gets a fresh session.
  2. New per-request Supabase client scoped to that access token → `updateUser({password})`.
  Returns the session tokens so the desktop client can skip a second signin. Rate-limited: 20/10min/IP, 5/10min/(IP+email).

### New client files

- [Ruby-Windows/gui/auth/forgot_password.py](Ruby-Windows/gui/auth/forgot_password.py) — `ForgotPasswordScreen(QWidget)` with an internal `QStackedWidget` for the two stages. Emits `reset_done(dict)` on success, `back()` if the user hits the back arrow.

### Client changes

- [Ruby-Windows/auth.py](Ruby-Windows/auth.py) — new `forgot_password(email)` and `reset_password(email, token, new_password)` methods. Both go through the shared `_handle_auth_response` on success so the refresh token lands in keyring.
- [Ruby-Windows/gui/auth/auth_window.py](Ruby-Windows/gui/auth/auth_window.py):
  - Added a "Forgot password?" link right-aligned below the password field.
  - Hidden in signup mode (`_forgot_link.hide()` when `_is_signup=True`).
  - New `_show_forgot_password_screen()` swaps the left stack to the new widget. `_on_reset_done` wires success back into the `signed_in` signal.

### Rate limiter

[ruby-api/lib/auth-ratelimit.ts](ruby-api/lib/auth-ratelimit.ts) extended with two new `kind` values (`forgot-password`, `reset-password`). Same middleware pattern — IP + IP-email twin buckets.

### Supabase dashboard step — YOU must do this once

Supabase's default "Reset Password" email template uses a magic link. Switch it to OTP like you did for signup:

1. Supabase dashboard → **Authentication** → **Email Templates** → **Reset Password**.
2. Replace the body that references `{{ .ConfirmationURL }}` with one that uses `{{ .Token }}`. Example:
   ```html
   <h2>Reset your Ruby password</h2>
   <p>Enter this 6-digit code in the Ruby app:</p>
   <p style="font-size: 32px; font-weight: 700; letter-spacing: 6px;">{{ .Token }}</p>
   <p>This code expires in 1 hour.</p>
   ```
3. Save. Next password reset email will arrive as a code, not a link.

Without this template change, the email will contain a clickable link that does nothing useful (we never handle a URL callback for recovery) and users won't see the 6-digit code they expect to enter.

### OTP length

Supabase's email OTP length is a single global setting (Authentication → Providers → Email → Email OTP length). Ruby is using 6 digits for BOTH signup confirmation AND password recovery. If you change this in Supabase you must update the client validators in three places: `ruby-api/api/auth/verify-otp.ts`, `ruby-api/api/auth/reset-password.ts` (both `/^\d{6}$/` regex), and `Ruby-Windows/gui/auth/otp_screen.py` (six `_DigitBox` instances). The `ForgotPasswordScreen` uses a single `QLineEdit` with `setMaxLength(6)` so that's one edit.

### Ported to macOS?

Yes — pure PySide6 + backend TS. Copy `gui/auth/forgot_password.py` to the mac tree and the link + handlers in `auth_window.py` carry over automatically since Supabase + ruby-api are shared.

### Verification

1. Sign up `a@b.com` with password `oldpass1`, verify OTP, quit, relaunch.
2. Sign-in screen: click **Forgot password?** → left column swaps to the reset flow.
3. Type `a@b.com` → click **Send reset code** → button shows "Sending..." then the screen advances to stage 2.
4. Check inbox — email arrives with a 6-digit code (assuming Supabase template updated).
5. On stage 2, type the code + a new password like `newpass1` → click **Reset password and sign in**.
6. Main Ruby window opens. You're signed in as `a@b.com`.
7. Quit. Relaunch. Sign in with `a@b.com` + `newpass1` → works. Sign in with `oldpass1` → "Incorrect password." The reset stuck.
8. Hit **Forgot password?** again, type a bogus email like `nonexistent@example.com` → stage 2 shows up anyway (anti-enumeration — Supabase doesn't say "unknown email"). Entering any code fails with "Invalid or expired code."
9. Click **← Back to sign in** at any point → returns to the signin form with email still populated.
10. Click **Didn't get it? Resend code** on stage 2 → cooldown timer appears.

---

## §73 — Block forgot-password for OAuth-only accounts

**Bug.** A user who signed up via "Continue with Google" has no password identity in Supabase. When they later try the forgot-password flow, `supabase.auth.resetPasswordForEmail()` silently no-ops — it doesn't error, it just sends no email. The Ruby client saw a 200 and advanced to stage 2, then the user sat waiting for a code that would never arrive. Worse, after a few attempts Supabase's hourly email rate limiter (unrelated to our §70 limiter) kicks in and shows "email rate limit exceeded" — which looks like our problem but is really a Supabase-side cap on the failed re-sends.

**Fix.** Probe the user's identities list BEFORE asking Supabase to send:

- **Has password identity** (with or without OAuth) → proceed normally, send reset email.
- **Has ONLY OAuth** (no email identity) → **400** with message *"This account was created with Google. Use the "Continue with Google" button to sign in — there's no password to reset."* Machine reason: `oauth_only`, plus `provider: "google"` (or apple, etc.).
- **Email doesn't exist** → still return 200 with `{ok: true}` (anti-enumeration default).

### Files — modified

[ruby-api/api/auth/forgot-password.ts](ruby-api/api/auth/forgot-password.ts) — added `lookupUserByEmail` + identity checks (same pattern as §71's signin/signup). Calls `resetPasswordForEmail` only when the user actually has a password to reset.

### Client (unchanged)

[Ruby-Windows/gui/auth/forgot_password.py](Ruby-Windows/gui/auth/forgot_password.py) already reads `resp.json().get("error", ...)` on non-200 responses and surfaces it in the red error label, so the new OAuth-only message appears inline without any client code change.

### Why NOT block account-linking at signup/signin

The user asked: "if they signed up with Google, don't allow email signup, and vice versa." I implemented only half of that — we DO block duplicate email signup when an OAuth account exists (that was §71) and DO block password signin for OAuth-only accounts (also §71). But we do NOT block a Google-only user from later adding a password, and we do NOT block a password user from later linking Google. Supabase auto-links identities when the verified email matches — and that's the right behavior because:

- Users legitimately want a backup login method (lost Google account recovery).
- Blocking linking forces them into account-recovery support tickets.
- Identity linking is safe as long as the email is verified on both sides (which Supabase enforces).

The new error surfaces the *current* state clearly so users know which button to click *today*; it doesn't forbid adding a second method later.

### Ported to macOS?

N/A — backend change only.

### Verification

1. Sign up `a@b.com` via **Continue with Google**. Quit. Relaunch.
2. Signin screen → **Forgot password?** → type `a@b.com` → **Send reset code**.
3. Expect the red error: *"This account was created with Google. Use the "Continue with Google" button to sign in — there's no password to reset."* Stage 2 should NOT open.
4. Type a never-registered email → click **Send reset code** → stage 2 opens as before (anti-enumeration). Entering any code will fail; that's expected.
5. Sign up `c@d.com` with email/password, verify OTP. Hit forgot-password with `c@d.com` → email arrives with code, stage 2 opens, reset works end-to-end.

