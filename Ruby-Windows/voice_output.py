"""Voice output — edge-tts with natural female voice (free, realistic)."""

import subprocess
import threading
import tempfile
import asyncio
import time
import os

try:
    import edge_tts
    HAS_EDGE = True
except ImportError:
    HAS_EDGE = False


class VoiceOutputManager:
    """TTS using edge-tts. Can be killed mid-speech.

    Voice + rate read from `settings` live so the user can change them
    from the Settings modal without restarting Ruby. `VOICE` is kept as
    a class-level default for the one code path that reads it before
    settings is imported (the "[tts] Ready" log line)."""

    is_speaking = False
    VOICE = "en-US-AriaNeural"
    DEFAULT_RATE_PCT = 30  # fallback if settings.tts_rate is missing

    @staticmethod
    def _current_voice() -> str:
        try:
            from settings import settings as _s
            v = _s.get("tts_voice")
            if isinstance(v, str) and v.strip():
                return v.strip()
        except Exception:
            pass
        return VoiceOutputManager.VOICE

    @staticmethod
    def _current_rate_str() -> str:
        """edge-tts rate format: '+30%', '-10%', '+0%'."""
        try:
            from settings import settings as _s
            pct = int(_s.get("tts_rate", VoiceOutputManager.DEFAULT_RATE_PCT))
        except Exception:
            pct = VoiceOutputManager.DEFAULT_RATE_PCT
        # Clamp to edge-tts valid range
        pct = max(-50, min(100, pct))
        sign = "+" if pct >= 0 else ""
        return f"{sign}{pct}%"
    # Rolling buffer of recently-spoken phrases so the voice input layer
    # can filter out its own TTS echoes ("I said X, then heard X — drop it").
    recent_tts: list[tuple[float, str]] = []
    RECENT_TTS_WINDOW_SEC = 15.0  # remember what we said for this long

    def __init__(self):
        self._lock = threading.Lock()
        self._current_process = None  # Track the playback process so we can kill it
        print(f"[tts] Ready (edge-tts, voice: {self.VOICE})", flush=True)

    @classmethod
    def _remember_tts(cls, text: str):
        now = time.time()
        # Append new + prune old entries
        cls.recent_tts = [
            (t, txt) for (t, txt) in cls.recent_tts
            if now - t < cls.RECENT_TTS_WINDOW_SEC
        ]
        cls.recent_tts.append((now, text.lower()))

    # Common words that don't count as "distinctive" overlap — they appear
    # in both TTS and user commands regularly.
    _TTS_STOPWORDS = frozenset({
        "the", "a", "an", "is", "are", "was", "were", "to", "for", "of",
        "on", "in", "at", "with", "and", "or", "but", "if", "then", "so",
        "i", "you", "my", "your", "me", "it", "this", "that", "these",
        "those", "do", "did", "does", "have", "has", "had", "be", "been",
        "can", "will", "would", "should", "could", "go", "going", "okay",
        "say", "said", "now", "next", "here", "there", "what", "when",
        "where", "how", "why", "please",
    })

    @classmethod
    def is_recent_tts_echo(cls, transcribed: str) -> bool:
        """Check if transcribed text looks like a fragment of recent TTS.

        Requires a HIGH bar — the transcribed text must share at least 3
        distinctive (non-stopword) words with a recent TTS phrase AND cover
        75% of the transcribed distinctive words. This prevents false
        positives on short common commands like 'do my X routine'.
        """
        if not transcribed:
            return False
        now = time.time()
        t_lower = transcribed.lower().strip()
        import re as _re
        t_words_all = set(_re.findall(r"[a-z']+", t_lower))
        t_distinctive = t_words_all - cls._TTS_STOPWORDS
        if len(t_distinctive) < 2:
            return False  # too short — can't reliably match

        for ts, said in cls.recent_tts:
            if now - ts > cls.RECENT_TTS_WINDOW_SEC:
                continue
            said_words = set(_re.findall(r"[a-z']+", said))
            said_distinctive = said_words - cls._TTS_STOPWORDS
            if not said_distinctive:
                continue
            overlap = t_distinctive & said_distinctive
            # Need at least 3 shared distinctive words, AND 75%+ of the
            # heard distinctive words must appear in the TTS phrase.
            if len(overlap) >= 3 and len(overlap) / len(t_distinctive) >= 0.75:
                return True
        return False

    def speak(self, text: str):
        """Speak in background — never blocks."""
        self._remember_tts(text)
        threading.Thread(target=self._speak, args=(text,), daemon=True).start()

    def speak_and_wait(self, text: str):
        """Speak and wait until done."""
        self._remember_tts(text)
        self._speak(text)

    def stop(self):
        """Kill TTS immediately."""
        if self._current_process:
            try:
                self._current_process.kill()
            except Exception:
                pass
            self._current_process = None
        VoiceOutputManager.is_speaking = False

    def _speak(self, text: str):
        with self._lock:
            VoiceOutputManager.is_speaking = True
            try:
                if HAS_EDGE:
                    try:
                        self._speak_edge(text)
                    except Exception as edge_err:
                        # edge-tts failed (usually WebSocket timeout to
                        # Microsoft's speech servers). Fall back to Windows
                        # SAPI so the user still hears the announcement.
                        print(f"[tts] edge-tts failed, using SAPI: {str(edge_err)[:120]}", flush=True)
                        try:
                            self._speak_sapi(text)
                        except Exception as sapi_err:
                            print(f"[tts] SAPI fallback also failed: {sapi_err}", flush=True)
                else:
                    self._speak_sapi(text)
            except Exception as e:
                print(f"[tts] Error: {e}", flush=True)
            finally:
                self._current_process = None
                time.sleep(0.3)
                VoiceOutputManager.is_speaking = False

    def _speak_edge(self, text: str):
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._edge_async(text))
        finally:
            loop.close()

    async def _edge_async(self, text: str):
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            tmppath = f.name

        try:
            # Read voice + rate fresh so settings changes take effect live
            voice = self._current_voice()
            rate = self._current_rate_str()
            communicate = edge_tts.Communicate(text, voice, rate=rate)
            # Hard 6-second timeout on the WebSocket download — if Microsoft's
            # speech server is slow/unreachable, bail fast so the caller can
            # fall back to SAPI instead of hanging for 30+ seconds.
            await asyncio.wait_for(communicate.save(tmppath), timeout=6.0)

            # Play — store process so it can be killed
            try:
                self._current_process = subprocess.Popen(
                    ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", tmppath],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                self._current_process.wait(timeout=15)
            except FileNotFoundError:
                self._current_process = subprocess.Popen(
                    ["powershell", "-Command",
                     f"Add-Type -AssemblyName PresentationCore; $p = New-Object System.Windows.Media.MediaPlayer; $p.Open([uri]'{tmppath}'); $p.Play(); Start-Sleep -Milliseconds 500; while($p.Position -lt $p.NaturalDuration.TimeSpan) {{ Start-Sleep -Milliseconds 100 }}; $p.Close()"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                self._current_process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                if self._current_process:
                    self._current_process.kill()
        finally:
            try:
                os.unlink(tmppath)
            except OSError:
                pass

    def _speak_sapi(self, text: str):
        safe = text.replace("'", "''").replace('"', '`"')
        cmd = f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Rate = 2; $s.Speak('{safe}')"
        self._current_process = subprocess.Popen(
            ["powershell", "-Command", cmd],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        try:
            self._current_process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self._current_process.kill()
