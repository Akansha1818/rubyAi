"""Learn routines from tutorial videos (YouTube or local files).

Flow (vision-augmented):
  1. Resolve source — clipboard URL or local path
  2. Download VIDEO (not just audio) if URL, else use local file directly
  3. Transcribe with Whisper (shared model) — capture segment-level timestamps
  4. Send transcript + segments to /api/video-steps for LLM step extraction
     → returns steps[], target_elements[], timestamps[]
  5. For each step with a timestamp, extract ONE frame via ffmpeg and call
     /api/vision-step to refine the target element from the screenshot
  6. Save as a routine in memory — steps store the vision-refined labels
     (unmatched=True so replay re-resolves via find_element_by_name)
"""

import base64
import os
import re
import subprocess
import tempfile
import threading
import ctypes


def _resolve_ffmpeg_path() -> str | None:
    """Find the ffmpeg binary. Tries imageio-ffmpeg's bundled wheel first
    (production-friendly — ships with the app via pip), then falls back to
    a system ffmpeg on PATH (dev convenience). Returns None if nothing works."""
    try:
        import imageio_ffmpeg
        path = imageio_ffmpeg.get_ffmpeg_exe()
        if path and os.path.exists(path):
            return path
    except Exception:
        pass

    # Fall back: ffmpeg on PATH
    try:
        result = subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=True,
        )
        if result.returncode == 0:
            return "ffmpeg"
    except Exception:
        pass

    return None


def _get_clipboard_text() -> str:
    """Read UTF-16 text from the Windows clipboard.

    Retries OpenClipboard a few times — another process can briefly hold a
    lock (e.g., browser, password manager). Never hangs forever.
    """
    try:
        import time as _t
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
        kernel32.GlobalSize.restype = ctypes.c_size_t

        CF_UNICODETEXT = 13
        opened = 0
        for _ in range(10):  # retry for up to ~500ms
            if user32.OpenClipboard(None):
                opened = 1
                break
            _t.sleep(0.05)
        if not opened:
            print("[learner] clipboard busy — couldn't open after retries", flush=True)
            return ""
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                size = kernel32.GlobalSize(handle)
                if size == 0:
                    return ""
                buf = ctypes.create_unicode_buffer(size // 2 + 1)
                ctypes.memmove(buf, ptr, min(size, (size // 2) * 2))
                text = buf.value or ""
            finally:
                kernel32.GlobalUnlock(handle)
            return text.strip()
        finally:
            user32.CloseClipboard()
    except Exception as e:
        print(f"[learner] clipboard read failed: {e}", flush=True)
        return ""


# App detection keywords for video transcript scanning. Each entry:
# (canonical_app_name, keyword_regex). The canonical app_name is what
# we store on the routine — it should match what `detect_app()` returns
# for that app when it's foregrounded.
_APP_KEYWORDS = [
    ("Figma", r"\bfigma\b"),
    ("Photoshop", r"\b(photoshop|adobe\s+photoshop)\b"),
    ("Illustrator", r"\b(illustrator|adobe\s+illustrator)\b"),
    ("Premiere", r"\b(premiere\s+pro|adobe\s+premiere|premiere)\b"),
    ("After Effects", r"\b(after\s+effects|adobe\s+after\s+effects)\b"),
    ("Word", r"\b(microsoft\s+word|ms\s+word|\bword\b(?!\s+(press|document|count)))"),
    ("Excel", r"\b(microsoft\s+excel|ms\s+excel|\bexcel\b)"),
    ("PowerPoint", r"\b(powerpoint|power\s*point)\b"),
    ("Outlook", r"\b(outlook|microsoft\s+outlook)\b"),
    ("Visual Studio Code", r"\b(vs\s*code|visual\s+studio\s+code|vscode)\b"),
    ("Visual Studio", r"\bvisual\s+studio\b(?!\s+code)"),
    ("Notion", r"\bnotion\b(?!\s+of)"),
    ("Slack", r"\bslack\b(?!\s+(line|jaw|off))"),
    ("Discord", r"\bdiscord\b"),
    ("Blender", r"\bblender\b"),
    ("Obs", r"\bobs\b(?:\s+(studio|program))?"),
    ("FL Studio", r"\bfl\s+studio\b"),
    ("Ableton", r"\bableton(\s+live)?\b"),
    ("Canva", r"\bcanva\b"),
    ("Gmail", r"\bgmail\b"),
    ("YouTube", r"\byoutube\b"),
    ("LinkedIn", r"\blinkedin\b"),
    ("ChatGPT", r"\b(chat\s*gpt|chatgpt)\b"),
    ("Github", r"\bgithub\b"),
    ("Chrome", r"\bgoogle\s+chrome\b"),
    ("Firefox", r"\bfirefox\b"),
]


def _detect_app_from_transcript(transcript: str) -> str:
    """Scan a tutorial transcript for app mentions. Returns the most-mentioned
    known app, or empty string if nothing crosses the threshold.

    Uses case-insensitive regex so "Figma", "figma", and "FIGMA" all count.
    Requires at least 3 mentions to reduce false positives (a narrator who
    says 'word' once while teaching Figma shouldn't derail).
    """
    if not transcript or len(transcript) < 50:
        return ""
    import re as _re
    text = transcript.lower()
    counts: dict[str, int] = {}
    for app, pattern in _APP_KEYWORDS:
        try:
            n = len(_re.findall(pattern, text, flags=_re.IGNORECASE))
        except _re.error:
            continue
        if n >= 3:  # minimum mention threshold
            counts[app] = n
    if not counts:
        return ""
    # Winner = highest mention count
    winner = max(counts.items(), key=lambda kv: kv[1])
    print(f"[learner] keyword scan: {dict(counts)} -> '{winner[0]}'", flush=True)
    return winner[0]


def _looks_like_url(s: str) -> bool:
    """Strict URL detection — must be a single-line clean URL, not a blob of
    text that happens to contain 'http' somewhere. Protects against multi-line
    clipboard content like terminal output, error messages, or code snippets."""
    if not s:
        return False
    s = s.strip()
    # Reject multi-line content outright
    if "\n" in s or "\r" in s:
        return False
    # Reject obviously too long for a URL (real URLs rarely exceed 500 chars)
    if len(s) > 500:
        return False
    # Reject if it contains whitespace in the middle (URLs don't have spaces)
    if any(c in s for c in (" ", "\t")):
        return False
    sl = s.lower()
    # Must start with a valid scheme
    if not (sl.startswith("http://") or sl.startswith("https://")):
        return False
    return True


def _looks_like_local_file(s: str) -> bool:
    s = (s or "").strip()
    return bool(s) and os.path.exists(s) and os.path.isfile(s)


class VideoLearner:
    """Orchestrates: clipboard/URL → audio → transcript → steps → routine."""

    def __init__(self, voice_input, voice_output, backend, memory, save_callback=None):
        self.voice_input = voice_input  # for transcribe_file
        self.voice_output = voice_output  # for speak
        self.backend = backend
        self.memory = memory
        # Optional injection: if provided, called instead of memory.save_routine
        # so app.py can route through duplicate-detection logic.
        # Signature: save_callback(name: str, app_name: str, steps: list) -> bool
        # Returns True if saved, False if deferred (waiting on user to resolve conflict).
        self.save_callback = save_callback
        self.cancelled = False
        self._tmpdir: str | None = None

    def cancel(self):
        self.cancelled = True

    def reset(self):
        self.cancelled = False

    def _say(self, text: str):
        """Fire-and-forget speak (non-blocking)."""
        try:
            self.voice_output.speak(text)
        except Exception:
            pass

    def _say_and_wait(self, text: str):
        try:
            self.voice_output.speak_and_wait(text)
        except Exception:
            pass

    def learn_from_source(self, routine_name: str, app_name: str, source_hint: str = ""):
        """Main entry point. Runs in a background thread.

        source_hint: optional — if empty, clipboard is read. If it's a URL or
        local file path, that's used directly.
        """
        print("[learner] >>> learn_from_source ENTERED", flush=True)
        self.reset()
        routine_name = (routine_name or "").strip() or f"{app_name} tutorial"

        # ── Step 1: Resolve source ────────────────────────────────────
        print("[learner] step 1: resolving source...", flush=True)
        source = source_hint.strip()
        if not source or (not _looks_like_url(source) and not _looks_like_local_file(source)):
            print("[learner] step 1: reading clipboard...", flush=True)
            clip = _get_clipboard_text()
            print(f"[learner] step 1: clipboard returned {len(clip)} chars", flush=True)
            if _looks_like_url(clip) or _looks_like_local_file(clip):
                source = clip
                print(f"[learner] step 1: using clipboard source", flush=True)
            else:
                print(f"[learner] step 1: clipboard contents not a URL/path: {clip[:80]!r}", flush=True)
                self._say_and_wait(
                    "I need a video link copied to your clipboard, or a file path. "
                    "Copy a YouTube link and try again."
                )
                return

        if self.cancelled:
            return

        print(f"[learner] Source: {source}", flush=True)
        print(f"[learner] Saving as: '{routine_name}' for app '{app_name}'", flush=True)

        # ── Step 2: Get media file (video preferred, audio fallback) ───
        media_path: str | None = None
        self._tmpdir = tempfile.mkdtemp(prefix="halo_video_")
        try:
            if _looks_like_url(source):
                print("[learner] step 2: downloading video via yt-dlp...", flush=True)
                self._say("Downloading the video. This will take a moment.")
                media_path = self._download_video(source)
                print(f"[learner] step 2: download returned: {media_path}", flush=True)
                if not media_path:
                    return  # _download_video already spoke the error
            else:
                media_path = source  # local file — ffmpeg + Whisper both handle mp4

            if self.cancelled:
                return

            # ── Step 3: Transcribe WITH segment timestamps ─────────────
            print("[learner] step 3: starting Whisper transcribe (this takes 60-180s)...", flush=True)
            self._say("Listening to the tutorial.")
            print(f"[learner] Transcribing {media_path}...", flush=True)
            transcript, segments = self.voice_input.transcribe_file_detailed(media_path)
            print(f"[learner] step 3: transcribe complete", flush=True)

            if self.cancelled:
                return

            if not transcript or len(transcript.split()) < 20:
                self._say_and_wait(
                    "That video didn't have enough narration for me to learn from."
                )
                return

            print(f"[learner] Transcript ({len(transcript)} chars, {len(segments)} segments)", flush=True)

            # ── Step 3.5: Local keyword scan for app detection ─────────
            # Whisper transcript says the tutorial target app hundreds of
            # times ("open Figma... click the File menu... in Figma you can...").
            # Scan before the backend call so if user paused in Word while
            # pasting a Figma tutorial link, we don't save it as a Word routine.
            keyword_app = _detect_app_from_transcript(transcript)
            if keyword_app and keyword_app.lower() != app_name.lower():
                print(f"[learner] target app: '{app_name}' -> '{keyword_app}' (keyword scan)", flush=True)
                app_name = keyword_app

            # ── Step 4: Extract steps via backend ──────────────────────
            self._say("Extracting the steps.")
            result = self.backend.get_video_steps(transcript, app_name, segments=segments)

            if self.cancelled:
                return

            if not isinstance(result, dict) or "error" in result:
                self._say_and_wait("I couldn't extract steps from that tutorial.")
                return

            steps = result.get("steps", []) or []
            targets = result.get("target_elements", []) or []
            timestamps = result.get("timestamps", []) or []

            # The LLM tells us which app the tutorial is actually about.
            # The user-supplied app_name is just where the URL was copied
            # from (usually a browser). Override with the detected app.
            detected_app = (result.get("target_app") or "").strip()
            if detected_app and detected_app.lower() not in (
                "brave", "chrome", "firefox", "edge", "browser", "safari", "opera", "unknown", ""
            ):
                if detected_app.lower() != app_name.lower():
                    print(f"[learner] target app: '{app_name}' -> '{detected_app}' (from transcript)", flush=True)
                app_name = detected_app
            elif detected_app and detected_app.lower() == app_name.lower():
                pass  # already correct
            else:
                # LLM couldn't tell, OR returned a browser. Keep what we had,
                # but warn so the user knows replay might land in the wrong app.
                if app_name.lower() in ("brave", "chrome", "firefox", "edge", "browser"):
                    print(f"[learner] WARNING: target app is a browser ('{app_name}') and LLM didn't detect a better one. Replay may misfire.", flush=True)

            n = min(len(steps), len(targets))
            steps = steps[:n]
            targets = targets[:n]
            # Pad timestamps to match length (missing ones become -1)
            timestamps = [
                float(timestamps[i]) if i < len(timestamps) and timestamps[i] is not None else -1
                for i in range(n)
            ]

            if n == 0:
                self._say_and_wait(
                    "That didn't seem like a tutorial with clickable steps."
                )
                return

            # ── Step 5: Vision refinement at each timestamp ─────────────
            # CONSERVATIVE policy: only override the transcript-extracted
            # label if vision is HIGH confidence AND the new label is
            # semantically related to the old one. The transcript-derived
            # label is usually correct; vision is here to fix obvious typos
            # and translations, not to second-guess the LLM.
            refined_targets = list(targets)
            if self._has_ffmpeg() and media_path.lower().endswith((".mp4", ".mkv", ".webm", ".mov", ".avi")):
                self._say("Looking at the screen for each step.")
                for i in range(n):
                    if self.cancelled:
                        return
                    ts = timestamps[i]
                    if ts < 0:
                        print(f"[learner] step {i+1}: no timestamp, keeping transcript label '{refined_targets[i]}'", flush=True)
                        continue
                    frame_b64 = self._extract_frame_b64(media_path, ts)
                    if not frame_b64:
                        print(f"[learner] step {i+1}: frame extract failed, keeping '{refined_targets[i]}'", flush=True)
                        continue
                    context = self._narration_around(segments, ts, window=4.0)
                    try:
                        vr = self.backend.get_vision_step(frame_b64, context, app_name)
                    except Exception as e:
                        print(f"[learner] step {i+1}: vision call failed: {e}", flush=True)
                        continue
                    vlabel = (vr or {}).get("target_element", "").strip()
                    vconf = float((vr or {}).get("confidence", 0.0) or 0.0)
                    old = refined_targets[i]

                    # Reject empty results
                    if not vlabel:
                        print(f"[learner] step {i+1}: vision returned empty, keeping '{old}'", flush=True)
                        continue

                    # Reject non-ASCII (localized labels won't match English UI)
                    if not vlabel.isascii():
                        print(f"[learner] step {i+1}: vision returned non-ASCII '{vlabel}', keeping '{old}'", flush=True)
                        continue

                    # Require high confidence for any override
                    if vconf < 0.7:
                        print(f"[learner] step {i+1}: vision conf too low ({vconf:.2f}), keeping '{old}'", flush=True)
                        continue

                    # If labels are similar (case-insensitive substring either way),
                    # prefer the vision label — it's likely a more accurate variant
                    # ("File" -> "File menu", "Lang" -> "Language").
                    old_l = old.lower().strip()
                    new_l = vlabel.lower().strip()
                    if old_l == new_l:
                        # Identical — no change to log
                        continue
                    similar = (
                        old_l in new_l
                        or new_l in old_l
                        or self._token_overlap(old_l, new_l) >= 0.5
                    )
                    if not similar:
                        # Vision wants to replace with something completely
                        # different (e.g. transcript said "Options" but vision
                        # said "File"). Distrust — keep the transcript label.
                        print(f"[learner] step {i+1}: vision contradicts transcript ('{old}' vs '{vlabel}'), keeping transcript", flush=True)
                        continue

                    refined_targets[i] = vlabel
                    print(f"[learner] step {i+1}: vision refined '{old}' -> '{vlabel}' (conf={vconf:.2f})", flush=True)
            else:
                if not self._has_ffmpeg():
                    print("[learner] ffmpeg not found — skipping vision refinement", flush=True)

            # ── Step 6: Save as routine ────────────────────────────────
            # source="video" tag tells the executor to use STRICT element
            # matching at replay time. Video narrators say specific words
            # ("File", "Options", "Language") and we should not fuzzy-match
            # those to wrapper-prefixed labels like "More Options".
            routine_steps = [
                {
                    "label": refined_targets[i],
                    "x": 0,
                    "y": 0,
                    "action": "click",
                    "unmatched": True,
                    "instruction": steps[i],
                    "video_timestamp": timestamps[i] if timestamps[i] >= 0 else None,
                    "source": "video",
                }
                for i in range(n)
            ]

            # Conflict-check route: if save_callback is provided, it handles
            # the duplicate prompt. Otherwise fall back to direct save.
            saved_now = True
            if self.save_callback:
                try:
                    saved_now = bool(self.save_callback(routine_name, app_name, routine_steps))
                except Exception as e:
                    print(f"[learner] save_callback failed, falling back: {e}", flush=True)
                    self.memory.save_routine(routine_name, app_name, routine_steps)
                    saved_now = True
            else:
                self.memory.save_routine(routine_name, app_name, routine_steps)

            if saved_now:
                # Refresh the GUI routine grid immediately
                try:
                    from gui.signals import get_bus
                    get_bus().routines_changed.emit()
                except Exception:
                    pass
                # Voice-first rename prompt — same flow as live recordings.
                # app.py's on_command sees `pending_rename_routine` and the
                # next "keep"/"rename" utterance decides. The GUI also shows
                # the NameDialog when rename is chosen.
                try:
                    import sys as _sys
                    main_mod = _sys.modules.get("__main__")
                    if main_mod is not None:
                        setattr(main_mod, "pending_rename_routine", routine_name)
                except Exception:
                    pass
                self._say_and_wait(
                    f"I learned {routine_name} with {n} steps from the video. "
                    f"Is that name good, or do you want to rename it?"
                )
                print(f"[learner] Done. Routine '{routine_name}' saved with {n} steps — awaiting rename decision.", flush=True)
            else:
                # Conflict — the callback already spoke the prompt and stored pending state
                print(f"[learner] Routine '{routine_name}' deferred — waiting on user conflict resolution", flush=True)

        finally:
            self._cleanup_tmpdir()

    @staticmethod
    def _find_cookies_file() -> str | None:
        """Look for a user-exported cookies.txt file in known locations.

        Priority:
          1. %APPDATA%\\Halo\\cookies.txt  (user installs it once)
          2. %USERPROFILE%\\.halo\\cookies.txt
          3. Halo-Windows\\cookies.txt     (dev convenience)
        """
        candidates = []
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(os.path.join(appdata, "Halo", "cookies.txt"))
        userprofile = os.environ.get("USERPROFILE")
        if userprofile:
            candidates.append(os.path.join(userprofile, ".halo", "cookies.txt"))
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "cookies.txt"))

        for p in candidates:
            if os.path.isfile(p):
                return p
        return None

    def _download_video(self, url: str) -> str | None:
        """yt-dlp: download a single combined mp4 (video + audio) under 720p to
        keep bandwidth/disk usage reasonable. Returns path or None."""
        try:
            import yt_dlp
        except ImportError:
            self._say_and_wait(
                "I need yt-dlp installed to download videos. Run pip install yt-dlp."
            )
            return None

        out_template = os.path.join(self._tmpdir or tempfile.gettempdir(), "video.%(ext)s")
        base_opts = {
            "format": "best[ext=mp4][height<=720]/best[height<=720]/best",
            "outtmpl": out_template,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "merge_output_format": "mp4",
            # Pretend to be a real browser so YouTube doesn't insta-block
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "extractor_args": {"youtube": {"player_client": ["web", "android", "ios"]}},
            "retries": 2,
        }

        # Point yt-dlp at our bundled ffmpeg so it doesn't need one on PATH
        ffmpeg_exe = self._ffmpeg_exe()
        if ffmpeg_exe and ffmpeg_exe != "ffmpeg":
            base_opts["ffmpeg_location"] = os.path.dirname(ffmpeg_exe)

        # Priority order for cookie sources:
        # 1. cookies.txt file in %APPDATA%\Halo\cookies.txt — most reliable,
        #    works across Chrome updates and while browser is running. User
        #    exports once using "Get cookies.txt LOCALLY" browser extension.
        # 2. Live browser extraction (brave/chrome/edge/firefox) — only works
        #    when browser is CLOSED and not using App-Bound Encryption.
        # 3. No cookies — works for unrestricted public videos.
        cookie_attempts: list[tuple[str, dict]] = []

        cookies_txt = self._find_cookies_file()
        if cookies_txt:
            cookie_attempts.append(("cookies.txt", {"cookiefile": cookies_txt}))

        cookie_attempts.extend([
            ("brave",   {"cookiesfrombrowser": ("brave",)}),
            ("chrome",  {"cookiesfrombrowser": ("chrome",)}),
            ("edge",    {"cookiesfrombrowser": ("edge",)}),
            ("firefox", {"cookiesfrombrowser": ("firefox",)}),
            ("none",    {}),
        ])

        last_error = None
        import sys, io
        real_stderr = sys.stderr
        found_path = None  # use a variable so we can return AFTER restoring stderr
        ffmpeg_missing = False

        for label, extra in cookie_attempts:
            if self.cancelled:
                break
            ydl_opts = {**base_opts, **extra}

            # Silence yt-dlp's stderr spam for just this attempt, but keep the
            # StringIO so we can inspect it if things go sideways.
            captured = io.StringIO()
            sys.stderr = captured
            try:
                print(f"[learner] yt-dlp attempt: cookies={label}", flush=True)
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                # yt-dlp may rename after post-processing — try many extensions
                base, _ = os.path.splitext(filename)
                for ext in (".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".mov", ".avi", ".flv", ".ogg", ".wav"):
                    candidate = base + ext
                    if os.path.exists(candidate):
                        found_path = candidate
                        break
                if not found_path and os.path.exists(filename):
                    found_path = filename
                if not found_path and self._tmpdir:
                    # Grab the LARGEST file in the tmp dir — that's almost
                    # certainly the downloaded video (not a sidecar .info.json
                    # or .part fragment)
                    candidates = []
                    for name in os.listdir(self._tmpdir):
                        full = os.path.join(self._tmpdir, name)
                        if os.path.isfile(full):
                            # Skip obviously-partial / metadata files
                            lower = name.lower()
                            if any(lower.endswith(s) for s in (".part", ".ytdl", ".info.json", ".description", ".json")):
                                continue
                            try:
                                size = os.path.getsize(full)
                            except OSError:
                                size = 0
                            candidates.append((size, full))
                    if candidates:
                        candidates.sort(reverse=True)  # largest first
                        biggest = candidates[0]
                        if biggest[0] > 1024:  # at least 1KB — skip empty files
                            found_path = biggest[1]
                if found_path:
                    sys.stderr = real_stderr
                    print(f"[learner] yt-dlp success via {label}", flush=True)
                    return found_path
                # Ran without exception but no file found — dump the captured
                # stderr so we can see what yt-dlp was complaining about.
                captured_text = captured.getvalue().strip()
                last_error = f"downloaded but file not found. stderr: {captured_text[:400]}"
                print(f"[learner] {label} no-file, stderr: {captured_text[:240]}", flush=True)
            except Exception as e:
                last_error = str(e)
                msg = last_error.lower()
                # Order matters: cookies-from-browser failures include "not found"
                # so check them FIRST before the generic "not found" branch.
                if "cookiesfrombrowser" in msg or "could not copy" in msg or "decrypt" in msg or "dpapi" in msg:
                    print(f"[learner] {label} cookie access blocked (browser open or encrypted), trying next", flush=True)
                elif "could not find firefox cookies" in msg or "profile not found" in msg:
                    print(f"[learner] {label} cookies unavailable, trying next", flush=True)
                elif "sign in" in msg or "confirm you" in msg or "captcha" in msg or "not a bot" in msg:
                    print(f"[learner] {label} hit bot-block, trying next cookie source", flush=True)
                # ONLY treat as "ffmpeg missing" if the error actually says so —
                # NOT just any mention of ffmpeg (post-processors leak the word).
                elif ("ffmpeg is not installed" in msg
                      or "ffmpeg not found" in msg
                      or "unable to find ffmpeg" in msg
                      or "you have requested merging" in msg and "ffmpeg" in msg):
                    # Double-check: re-resolve ffmpeg. If it's actually there,
                    # this was a PATH/arg issue, not a missing binary.
                    if self._ffmpeg_exe():
                        print(f"[learner] {label} ffmpeg-related error but binary exists, treating as transient: {last_error[:160]}", flush=True)
                    else:
                        ffmpeg_missing = True
                        break
                else:
                    # Log the full error first-time so we can diagnose further
                    print(f"[learner] {label} failed: {last_error[:240]}", flush=True)
            finally:
                sys.stderr = real_stderr

        sys.stderr = real_stderr

        if ffmpeg_missing:
            self._say_and_wait(
                "I need ffmpeg installed for this feature. Install ffmpeg and try again."
            )
            return None

        # All attempts exhausted
        print(f"[learner] yt-dlp ALL attempts failed. Last error: {last_error}", flush=True)
        if last_error and ("sign in" in last_error.lower() or "bot" in last_error.lower() or "confirm" in last_error.lower()):
            self._say_and_wait(
                "YouTube is blocking automated downloads for this video. "
                "Open the video in your browser and play it for a few seconds, "
                "then ask me to watch it again. That usually fixes it."
            )
        elif last_error and "private" in last_error.lower():
            self._say_and_wait("That video is private. I can only learn from public videos.")
        elif last_error and "unavailable" in last_error.lower():
            self._say_and_wait("That video isn't available. Try a different one.")
        else:
            self._say_and_wait(
                "I couldn't download that video. If you have it as a local file, "
                "copy its file path instead of the YouTube link and try again."
            )
        return None

    # ── Frame extraction + narration helpers ──────────────────────────

    _FFMPEG_CHECKED: bool = False
    _FFMPEG_PATH: str | None = None  # cached resolved path (or None)

    @classmethod
    def _ffmpeg_exe(cls) -> str | None:
        if not cls._FFMPEG_CHECKED:
            cls._FFMPEG_CHECKED = True
            cls._FFMPEG_PATH = _resolve_ffmpeg_path()
            if cls._FFMPEG_PATH:
                print(f"[learner] ffmpeg: {cls._FFMPEG_PATH}", flush=True)
            else:
                print("[learner] ffmpeg: NOT FOUND (vision refinement disabled)", flush=True)
        return cls._FFMPEG_PATH

    def _has_ffmpeg(self) -> bool:
        return self._ffmpeg_exe() is not None

    def _extract_frame_b64(self, video_path: str, timestamp_sec: float, max_width: int = 1280) -> str | None:
        """Use ffmpeg to pull a single frame at the given timestamp,
        downscale to max_width, and return as base64 PNG."""
        if not self._tmpdir:
            return None
        ffmpeg = self._ffmpeg_exe()
        if not ffmpeg:
            return None
        out_path = os.path.join(self._tmpdir, f"frame_{int(timestamp_sec * 100)}.png")
        try:
            cmd = [
                ffmpeg,
                "-hide_banner", "-loglevel", "error",
                "-ss", f"{max(0.0, timestamp_sec):.2f}",
                "-i", video_path,
                "-frames:v", "1",
                "-vf", f"scale='min({max_width},iw)':-2",
                "-y",
                out_path,
            ]
            subprocess.run(cmd, check=True, timeout=15,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not os.path.exists(out_path):
                return None
            with open(out_path, "rb") as f:
                data = f.read()
            return base64.b64encode(data).decode("ascii")
        except Exception as e:
            print(f"[learner] frame extract failed at {timestamp_sec}s: {e}", flush=True)
            return None

    @staticmethod
    def _token_overlap(a: str, b: str) -> float:
        """Jaccard overlap on word tokens. Returns 0..1."""
        ta = set(re.findall(r"[a-z0-9]+", a.lower()))
        tb = set(re.findall(r"[a-z0-9]+", b.lower()))
        if not ta or not tb:
            return 0.0
        inter = len(ta & tb)
        union = len(ta | tb)
        return inter / union if union else 0.0

    @staticmethod
    def _narration_around(segments: list, timestamp_sec: float, window: float = 4.0) -> str:
        """Collect the narration within +/- window seconds of the given time."""
        if not segments:
            return ""
        lo = timestamp_sec - window
        hi = timestamp_sec + window
        hits = []
        for seg in segments:
            try:
                s, e, t = float(seg.get("start", 0)), float(seg.get("end", 0)), seg.get("text", "")
            except Exception:
                continue
            # Include segments that overlap the window at all
            if e >= lo and s <= hi:
                hits.append(t)
        return " ".join(h.strip() for h in hits).strip()

    def _cleanup_tmpdir(self):
        if self._tmpdir and os.path.isdir(self._tmpdir):
            try:
                import shutil
                shutil.rmtree(self._tmpdir, ignore_errors=True)
            except Exception:
                pass
        self._tmpdir = None
