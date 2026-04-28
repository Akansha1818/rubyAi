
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

    is_speaking = False
    VOICE = "en-US-AriaNeural"
    DEFAULT_RATE_PCT = 30

    _LANGUAGE_VOICES: dict[str, str] = {
        "english":    "en-US-AriaNeural",
        "spanish":    "es-ES-ElviraNeural",
        "french":     "fr-FR-DeniseNeural",
        "german":     "de-DE-KatjaNeural",
        "italian":    "it-IT-ElsaNeural",
        "portuguese": "pt-BR-FranciscaNeural",
        "russian":    "ru-RU-SvetlanaNeural",
        "japanese":   "ja-JP-NanamiNeural",
        "korean":     "ko-KR-SunHiNeural",
        "chinese":    "zh-CN-XiaoxiaoNeural",
        "mandarin":   "zh-CN-XiaoxiaoNeural",
        "cantonese":  "zh-HK-HiuMaanNeural",
        "hindi":      "hi-IN-SwaraNeural",
        "arabic":     "ar-SA-ZariyahNeural",
        "turkish":    "tr-TR-EmelNeural",
        "dutch":      "nl-NL-ColetteNeural",
        "polish":     "pl-PL-ZofiaNeural",
        "swedish":    "sv-SE-SofieNeural",
        "norwegian":  "nb-NO-PernilleNeural",
        "danish":     "da-DK-ChristelNeural",
        "finnish":    "fi-FI-SelmaNeural",
        "greek":      "el-GR-AthinaNeural",
        "hebrew":     "he-IL-HilaNeural",
        "thai":       "th-TH-PremwadeeNeural",
        "vietnamese": "vi-VN-HoaiMyNeural",
        "indonesian": "id-ID-GadisNeural",
        "malay":      "ms-MY-YasminNeural",
        "filipino":   "fil-PH-BlessicaNeural",
        "tagalog":    "fil-PH-BlessicaNeural",
        "bengali":    "bn-IN-TanishaaNeural",
        "tamil":      "ta-IN-PallaviNeural",
        "telugu":     "te-IN-ShrutiNeural",
        "marathi":    "mr-IN-AarohiNeural",
        "gujarati":   "gu-IN-DhwaniNeural",
        "urdu":       "ur-PK-UzmaNeural",
        "ukrainian":  "uk-UA-PolinaNeural",
        "czech":      "cs-CZ-VlastaNeural",
        "hungarian":  "hu-HU-NoemiNeural",
        "romanian":   "ro-RO-AlinaNeural",
    }

    @classmethod
    def voice_for_language(cls, language: str) -> str:
        if not language:
            return cls._current_voice()
        key = language.strip().lower()
        return cls._LANGUAGE_VOICES.get(key, cls._current_voice())

    def speak_in_language(self, text: str, language: str):
        self._remember_tts(text)
        voice = self.voice_for_language(language)
        gen = self._current_generation()
        threading.Thread(
            target=self._speak_with_voice, args=(text, voice, gen), daemon=True,
        ).start()

    def _speak_with_voice(self, text: str, voice: str, gen: int = -1):
        if gen != -1 and gen != self._current_generation():
            return
        with self._lock:
            if gen != -1 and gen != self._current_generation():
                return
            VoiceOutputManager.is_speaking = True
            try:
                if HAS_EDGE:
                    try:
                        self._speak_edge_with_voice(text, voice)
                    except Exception as edge_err:
                        print(
                            f"[tts] edge-tts ({voice}) failed: {str(edge_err)[:120]} "
                            "— skipping TTS for this non-English utterance so "
                            "the SAPI fallback doesn't read it in phoneticized English.",
                            flush=True,
                        )
                else:
                    pass
            except Exception as e:
                print(f"[tts] voice-override error: {e}", flush=True)
            finally:
                self._current_process = None
                time.sleep(0.3)
                VoiceOutputManager.is_speaking = False

    def _speak_edge_with_voice(self, text: str, voice: str):
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._edge_async_with_voice(text, voice))
        finally:
            loop.close()

    async def _edge_async_with_voice(self, text: str, voice: str):
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            tmppath = f.name
        try:
            rate = self._current_rate_str()
            timeout = 12.0 if not voice.startswith("en-") else 6.0
            print(f"[tts] synth in {voice} (timeout {timeout}s)", flush=True)
            communicate = edge_tts.Communicate(text, voice, rate=rate)
            await asyncio.wait_for(communicate.save(tmppath), timeout=timeout)
            try:
                self._current_process = subprocess.Popen(
                    ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", tmppath],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                self._current_process.wait(timeout=15)
            except FileNotFoundError:
                self._current_process = subprocess.Popen(
                    ["powershell", "-Command",
                     f"Add-Type -AssemblyName PresentationCore; $p = New-Object System.Windows.Media.MediaPlayer; $p.Open([uri]'{tmppath}'); $p.Play(); Start-Sleep -Milliseconds 500; while($p.Position -lt $p.NaturalDuration.TimeSpan) {{ Start-Sleep -Milliseconds 100 }}; $p.Close()"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
        try:
            from settings import settings as _s
            pct = int(_s.get("tts_rate", VoiceOutputManager.DEFAULT_RATE_PCT))
        except Exception:
            pct = VoiceOutputManager.DEFAULT_RATE_PCT
        pct = max(-50, min(100, pct))
        sign = "+" if pct >= 0 else ""
        return f"{sign}{pct}%"
    recent_tts: list[tuple[float, str]] = []
    RECENT_TTS_WINDOW_SEC = 15.0

    _generation = 0
    _generation_lock = threading.Lock()

    def __init__(self):
        self._lock = threading.Lock()
        self._current_process = None
        print(f"[tts] Ready (edge-tts, voice: {self.VOICE})", flush=True)

    @classmethod
    def _current_generation(cls) -> int:
        with cls._generation_lock:
            return cls._generation

    @classmethod
    def _bump_generation(cls) -> None:
        with cls._generation_lock:
            cls._generation += 1

    @classmethod
    def _remember_tts(cls, text: str):
        now = time.time()
        cls.recent_tts = [
            (t, txt) for (t, txt) in cls.recent_tts
            if now - t < cls.RECENT_TTS_WINDOW_SEC
        ]
        cls.recent_tts.append((now, text.lower()))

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
        if not transcribed:
            return False
        now = time.time()
        t_lower = transcribed.lower().strip()
        import re as _re
        t_words_all = set(_re.findall(r"[a-z']+", t_lower))
        t_distinctive = t_words_all - cls._TTS_STOPWORDS
        if len(t_distinctive) < 2:
            return False

        for ts, said in cls.recent_tts:
            if now - ts > cls.RECENT_TTS_WINDOW_SEC:
                continue
            said_words = set(_re.findall(r"[a-z']+", said))
            said_distinctive = said_words - cls._TTS_STOPWORDS
            if not said_distinctive:
                continue
            overlap = t_distinctive & said_distinctive
            if len(overlap) >= 3 and len(overlap) / len(t_distinctive) >= 0.75:
                return True
        return False

    def speak(self, text: str, allow_sapi: bool = True):
        self._remember_tts(text)
        gen = self._current_generation()
        threading.Thread(
            target=self._speak, args=(text, gen, allow_sapi), daemon=True,
        ).start()

    def speak_and_wait(self, text: str, allow_sapi: bool = True):
        self._remember_tts(text)
        self._speak(text, self._current_generation(), allow_sapi)

    def stop(self):
        self._bump_generation()
        if self._current_process:
            try:
                self._current_process.kill()
            except Exception:
                pass
            self._current_process = None
        VoiceOutputManager.is_speaking = False

    def _speak(self, text: str, gen: int = -1, allow_sapi: bool = True):
        if gen != -1 and gen != self._current_generation():
            return
        with self._lock:
            if gen != -1 and gen != self._current_generation():
                return
            VoiceOutputManager.is_speaking = True
            try:
                if HAS_EDGE:
                    try:
                        self._speak_edge(text)
                    except Exception as edge_err:
                        print(
                            f"[tts] edge-tts failed: {str(edge_err)[:120]}",
                            flush=True,
                        )
                        if allow_sapi:
                            if gen != -1 and gen != self._current_generation():
                                return
                            try:
                                self._speak_sapi(text)
                            except Exception as sapi_err:
                                print(f"[tts] SAPI fallback also failed: {sapi_err}", flush=True)
                        else:
                            print("[tts] allow_sapi=False — staying silent", flush=True)
                else:
                    if allow_sapi:
                        self._speak_sapi(text)
                    else:
                        print("[tts] edge-tts unavailable + allow_sapi=False — silent", flush=True)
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
            voice = self._current_voice()
            rate = self._current_rate_str()
            communicate = edge_tts.Communicate(text, voice, rate=rate)
            await asyncio.wait_for(communicate.save(tmppath), timeout=6.0)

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
