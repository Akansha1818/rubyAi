# Ruby — macOS Port Handoff Brief

## What Ruby is

Ruby is a **voice-driven desktop assistant** that guides users through UI tasks with a glowing cursor overlay. User says *"Ruby, add a table in Word"*, Ruby scans the UI, plans steps via an LLM, and points the orange cursor at each element while speaking instructions. It also **learns routines** — either from the user's own clicks (recording) or from YouTube tutorials (video learning with Whisper + vision).

**Windows version is complete and working** — see `Ruby-Windows/`. Your job is to build `Ruby-Mac/` with identical features.

---

## The goal

A working macOS version with **feature parity** to Windows. All of these should work:

- ✅ Voice commands with wake word "ruby"
- ✅ Smart Whisper prompt (learned vocabulary)
- ✅ Guide flow (voice → plan → cursor → click detection → next step)
- ✅ Record routine (observe user clicks, save as named macro)
- ✅ Replay routine (point cursor at each saved step)
- ✅ Video learning (YouTube URL → transcribe → extract steps → save routine)
- ✅ Vision refinement (Gemini/Groq fallback for tutorial frames)
- ✅ Exclusive modes (stop-only listening during recording/learning)
- ✅ Conflict detection (duplicate routine prompt)
- ✅ Action-gated step advancement (wait for click, not timer)
- ✅ Overlay cursor with orange SVG + pill text box

---

## Architecture — what to reuse, what to rewrite

### Reuse as-is (cross-platform, copy verbatim)

Copy these files directly from `Ruby-Windows/` to `Ruby-Mac/` — they don't touch the OS:

- `backend_client.py` — HTTP client for ruby-api
- `memory.py` — knowledge base (just swap the APPDATA path for `~/Library/Application Support/Ruby`)
- `recorder.py` — uses the mouse hook via a shared helper; logic itself is platform-agnostic
- `video_learner.py` — **mostly** — the clipboard helper `_get_clipboard_text()` is Win32, needs replacement. Everything else (yt-dlp, ffmpeg, Whisper, vision) is cross-platform
- `agents/planner.py`, `agents/executor.py`, `agents/critic.py`, `agents/search.py` — pure logic
- `voice_input.py` — uses `sounddevice` + `faster-whisper`, both cross-platform
- `browser_bridge.py` — HTTP server, cross-platform
- `screen_capture.py` — uses Pillow ImageGrab, cross-platform
- `ruby-api/` — backend is 100% the same, no changes

### Rewrite for macOS (the hard parts)

These are the 4 native-facing modules. **Create Mac-native versions with the same public API so the rest of the code doesn't care.**

#### 1. `ui_elements.py` — UI automation
**Windows**: uses `pywinauto` with UIA backend to enumerate visible UI elements.
**macOS**: use PyObjC + Accessibility API (AXUIElement).

Required functions (keep these signatures identical):
```python
def get_ui_elements(app_name: str = None, max_elements=500) -> list[dict]:
    """Return list of {label, x, y, width, height, id} for visible clickable elements."""

def find_element_by_name(target: str, elements: list[dict]) -> dict | None:
    """Fuzzy match by label, return the best element or None."""

def find_window_by_app(app_name: str):
    """Return an opaque window handle (hwnd on Windows, AXUIElement on Mac)."""
```

**macOS implementation notes:**
- `AXUIElementCreateApplication(pid)` gets the top-level accessibility element for an app
- `AXUIElementCopyAttributeValue(element, kAXChildrenAttribute)` walks the tree
- `kAXPositionAttribute` + `kAXSizeAttribute` give coordinates
- `kAXTitleAttribute` / `kAXDescriptionAttribute` / `kAXValueAttribute` give labels
- **Requires Accessibility permission** — user must grant it in System Settings → Privacy & Security → Accessibility, then restart the app
- Check permission at startup: `AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})`
- If denied, speak a clear message via TTS and exit gracefully

Watch out for Electron apps (Figma, VS Code, Discord) — they may need `AX_ENHANCED_ACCESSIBILITY` or won't expose a useful tree at all. Log element counts per app to diagnose.

#### 2. `overlay.py` — transparent always-on-top cursor
**Windows**: pygame window + Win32 layered window attributes (WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOPMOST, SetLayeredWindowAttributes color-key).
**macOS**: NSWindow via PyObjC with these attributes:
- `setLevel_(NSStatusWindowLevel + 1)` — above normal windows
- `setOpaque_(False)` + `setBackgroundColor_(NSColor.clearColor())`
- `setIgnoresMouseEvents_(True)` — click-through
- `setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorStationary)`
- `setStyleMask_(NSBorderlessWindowMask)`

Keep the public API:
```python
class RubyOverlay:
    def start(self): ...
    def animate_to(self, x: float, y: float, label: str = ""): ...
    def show_step(self, text: str, x: float, y: float): ...
    def show_error(self, message: str): ...
    def hide_cursor(self): ...
    def quit(self): ...
```

The cursor graphic is an orange SVG arrow (path coordinates in `Ruby-Windows/overlay.py` `_build_cursor_surface`). Port the same visual design — rasterize to a PNG and blit via NSImage, or use CoreGraphics directly.

#### 3. `step_watcher.py` — low-level mouse hook
**Windows**: `SetWindowsHookExW(WH_MOUSE_LL, ...)` in a dedicated thread with a Win32 message pump.
**macOS**: `Quartz.CGEventTap` via PyObjC. Specifically:
- `CGEventTapCreate(tapLocation, placement, options, eventsOfInterest, callback, refcon)`
- `eventsOfInterest = CGEventMaskBit(kCGEventLeftMouseUp)`
- Tap placement: `kCGHeadInsertEventTap`
- **Requires Input Monitoring permission** in System Settings → Privacy & Security → Input Monitoring

Keep the public API:
```python
class StepWatcher:
    def __init__(self, get_elements_fn, is_running_fn): ...
    def snapshot(self, elements: list[dict]) -> set: ...
    def wait_for_step_complete(self, target_name, target_xy, pre_snapshot, timeout=30.0, click_radius=None) -> bool: ...

def shutdown_hook(): ...  # module-level, cleans up the event tap
```

Also the `RoutineRecorder` in `recorder.py` uses `step_watcher._get_shared_hook()` to read clicks — make sure that helper still works.

#### 4. `app.py` — foreground app detection + window management

Three Windows-specific functions to rewrite:

```python
def detect_app(text: str) -> str:
    # Currently uses GetForegroundWindow → GetWindowThreadProcessId → QueryFullProcessImageNameW → .exe mapping
    # Replace with NSWorkspace.sharedWorkspace().frontmostApplication().localizedName()
    # Maintain the same "user said an app name explicitly overrides foreground" logic at the top

def _detect_foreground_app_name() -> str:
    # Simpler version used for the Whisper prompt — same NSWorkspace approach

def _bring_app_to_foreground(app_name: str) -> bool:
    # Currently uses SetForegroundWindow + BringWindowToTop
    # Replace with NSRunningApplication.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
```

App name map (currently hardcoded `.exe` names in `app.py` lines 148-169) should become a bundle-ID → friendly-name map for macOS:
```python
EXE_MAP_MAC = {
    "com.microsoft.VSCode": "Visual Studio Code",
    "com.brave.Browser": "Brave",
    "com.google.Chrome": "Chrome",
    "com.figma.Desktop": "Figma",
    "com.microsoft.Word": "Word",
    "com.microsoft.Excel": "Excel",
    ...
}
```

### Small fixes scattered across the code

- `memory.py` line 13-18 — APPDATA path → already has a darwin branch using `~/Library/Application Support`
- `voice_output.py` `_speak_sapi` — replace the PowerShell SAPI fallback with `subprocess.run(["say", text])` on macOS. Also `afplay` instead of the PowerShell MediaPlayer fallback.
- `video_learner.py` `_get_clipboard_text()` — replace Win32 clipboard with `subprocess.run(["pbpaste"], capture_output=True, text=True).stdout` or NSPasteboard via PyObjC
- `requirements.txt` — remove `pywinauto`, `pygetwindow`, `pyttsx3` on Mac; add `pyobjc-core`, `pyobjc-framework-Cocoa`, `pyobjc-framework-Quartz`, `pyobjc-framework-ApplicationServices`

---

## Suggested build order

Don't try to port everything at once. Build one layer at a time and test after each:

1. **Setup** — copy `Ruby-Windows/` → `Ruby-Mac/`, update requirements, install pip packages
2. **Paths + memory** — fix APPDATA → Library Application Support, verify memory loads
3. **Voice I/O** — test mic + Whisper works on Mac (should "just work" — same libraries)
4. **TTS fallback** — swap SAPI for `say`, confirm edge-tts still works
5. **App detection** — replace Win32 with NSWorkspace, test `detect_app` returns right names
6. **Clipboard** — swap Win32 clipboard with pbpaste, test the video learner start
7. **UI element scanning** — the hard one. Start with a simple AX walker, test on TextEdit/Safari first, then harder apps like Figma
8. **Overlay** — get a transparent NSWindow with the cursor drawn, test it's click-through and above other windows
9. **Mouse hook** — CGEventTap for click detection, wire into StepWatcher and RoutineRecorder
10. **End-to-end test** — voice command → guide → cursor → click → advance → done
11. **Tutorial learning** — test the full video learn → replay flow

**After each step, run the app and verify it still boots cleanly.** Don't move to the next step until the current one works.

---

## Known macOS quirks to expect

1. **Permissions** — on first run, macOS will show permission prompts for Accessibility, Input Monitoring, and possibly Microphone/Screen Recording. The app needs to handle denial gracefully (speak an error, don't crash).

2. **Signing + notarization** — for distribution later. Not a concern during dev.

3. **Electron apps (Figma, VS Code, Slack, Discord)** — accessibility trees are often incomplete. May need `defaults write NSGlobalDomain NSRequiresAquaSystemAppearance -bool Yes` or specific flags. Log element counts to see what's missing.

4. **Retina scaling** — screen coordinates are in logical points, not pixels. Be careful with DPI scaling if you rasterize images.

5. **pygame on Mac** — works but needs `SDL_VIDEODRIVER=cocoa` sometimes. May be easier to ditch pygame entirely for the overlay and use a pure NSWindow/NSImageView approach.

6. **`say` command** — the default macOS voice is fine but slow. Consider passing `-v Samantha -r 200` for a closer match to Windows Aria cadence.

---

## How to work with Claude Code on this

Claude Code is good at following this kind of iterative plan. Suggested first prompt to it:

> "Read MAC_PORT_BRIEF.md. I'm on macOS 14 (or whatever version). Start with step 1 of the build order: copy Ruby-Windows/ to Ruby-Mac/ and update requirements.txt for Mac. Don't try to fix anything platform-specific yet — just get the directory set up and tell me what pip packages I need to install."

Then proceed step by step. Each step should end with Claude running the app and confirming it boots cleanly before moving on.

**Don't** ask Claude to "port everything at once." That way lies 4000-line diffs that don't work. Step by step, verify as you go.

**Don't** skip testing on a real Mac. Every step should actually run. If something doesn't work, paste the error to Claude and let it iterate.

---

## What's already done (the Windows version)

As a reference, `Ruby-Windows/` has all these features working:

- Voice input (faster-whisper, wake word, VAD, smart prompt with learned vocab)
- Voice output (edge-tts with SAPI fallback)
- 5 agents: planner, executor, critic, memory, search
- Overlay (pygame + Win32 transparent layered window)
- Action-gated step advancement (mouse-hook click detection)
- Record / replay routines with conflict detection
- Video learning (yt-dlp → Whisper → LLM → vision refinement)
- Exclusive modes (stop-only during recording/learning)
- TTS echo filter + noise filter
- LLM-aware intent classification for all user responses
- Memory persistence across restarts
- Backend API for all LLM calls (parse-command, video-steps, vision-step, classify-stop, resolve-conflict)

Match this feature set in the Mac port. Don't add new features until parity is reached.

---

## Key files to read first

Before writing any Mac code, read these in order to understand how the Windows version works:

1. `Ruby-Windows/app.py` — main orchestrator, the voice → intent → action pipeline
2. `Ruby-Windows/ui_elements.py` — UI scanning (what you'll rewrite)
3. `Ruby-Windows/overlay.py` — cursor overlay (what you'll rewrite)
4. `Ruby-Windows/step_watcher.py` — click detection (what you'll rewrite)
5. `Ruby-Windows/voice_input.py` + `voice_output.py` — speech
6. `Ruby-Windows/video_learner.py` — tutorial learning
7. `Ruby-Windows/agents/executor.py` — how steps are executed
8. `ruby-api/server.ts` + any `api/*.ts` file — backend (unchanged)

Then start the build order at step 1.

Good luck. Ping @founder if you hit anything weird about the Windows version.
