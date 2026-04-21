"""Voice input — microphone capture + VAD + cloud transcription via Groq.

Whisper used to run locally via faster-whisper. Now all transcription is
routed through halo-api's /api/transcribe endpoint which calls Groq's
whisper-large-v3 with a rotating key pool. Faster, more accurate, no
gigabyte model download, no CPU burn during transcription.
"""

import base64
import io
import os
import sys
import threading
import queue
import struct
import tempfile
import time
import wave

import numpy as np
import sounddevice as sd

# VAD is still local — it's tiny and no reason to remote it
try:
    import webrtcvad
    HAS_VAD = True
except ImportError:
    HAS_VAD = False


class VoiceInputManager:
    """Manages always-on microphone listening with wake word detection.

    Audio is captured locally, packaged into a WAV, and POSTed to the
    Halo backend which forwards it to Groq Whisper.
    """

    SAMPLE_RATE = 16000
    CHANNELS = 1
    FRAME_DURATION_MS = 30  # webrtcvad frame size
    FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)
    WAKE_PHRASE = "halo"
    SILENCE_TIMEOUT = 1.5  # seconds of silence before ending command — long enough to survive "um" pauses

    # Class-level flag — set to True by app.py during exclusive modes
    # (recording, video learning) so the mic loop raises its energy
    # threshold and only captures LOUD, direct-into-mic speech.
    exclusive_mode_active: bool = False

    def __init__(self, on_command=None, prompt_provider=None, backend=None):
        """
        backend: an instance of BackendClient — required for transcription.
        If None, the manager tries to import and construct a default one
        lazily on first transcription.
        """
        self.on_command = on_command
        # Callable returning a string — smart Whisper prompt rebuilt per call.
        self.prompt_provider = prompt_provider
        self._backend = backend
        self._running = False
        self._stream = None
        self._thread = None
        self._audio_queue = queue.Queue()
        self.session_active = False  # True after wake word — stays active

        # VAD
        self._vad = None
        if HAS_VAD:
            self._vad = webrtcvad.Vad(2)  # aggressiveness 0-3

    def _get_backend(self):
        if self._backend is not None:
            return self._backend
        try:
            from backend_client import BackendClient
            self._backend = BackendClient()
        except Exception as e:
            print(f"[voice] Failed to init backend client: {e}", flush=True)
            self._backend = None
        return self._backend

    def start(self):
        """Start listening for wake word."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._thread.start()
        print("[voice] Listening started")

    def stop(self):
        """Stop listening."""
        self._running = False
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        print("[voice] Listening stopped")

    def _audio_callback(self, indata, frames, time_info, status):
        """Callback for sounddevice InputStream."""
        if status:
            print(f"[voice] Audio status: {status}")
        self._audio_queue.put(indata.copy())

    def _listen_loop(self):
        """Main listening loop — wake word detection then command capture."""
        try:
            self._stream = sd.InputStream(
                samplerate=self.SAMPLE_RATE,
                channels=self.CHANNELS,
                dtype="int16",
                blocksize=self.FRAME_SIZE,
                callback=self._audio_callback,
            )
            self._stream.start()
        except Exception as e:
            print(f"[voice] Failed to open mic: {e}")
            self._running = False
            return

        # Lazy-import to avoid circular dependency
        try:
            from voice_output import VoiceOutputManager
        except ImportError:
            VoiceOutputManager = None

        # Grace period after TTS finishes — mic is briefly suppressed to
        # let room acoustics/speaker echo die down before we re-arm.
        TTS_ECHO_GRACE_SEC = 0.3  # was 0.8 — cut to let user say "stop" mid-flow faster
        last_tts_end_time = 0.0

        speech_buffer = []
        silence_count = 0
        is_speaking = False
        # Thresholds are read from settings on every iteration so GUI
        # slider changes apply live without a restart.
        try:
            from settings import settings as _settings
        except ImportError:
            _settings = None
        def _threshold_normal():
            return _settings.get("mic_threshold_normal", 450) if _settings else 450
        def _threshold_exclusive():
            return _settings.get("mic_threshold_exclusive", 1800) if _settings else 1800
        # Seed locals so the first iteration has sensible values
        ENERGY_THRESHOLD_NORMAL = _threshold_normal()
        ENERGY_THRESHOLD_EXCLUSIVE = _threshold_exclusive()
        SILENCE_FRAMES_NEEDED = int(1.5 * self.SAMPLE_RATE / self.FRAME_SIZE)
        MAX_SPEECH_FRAMES = int(15.0 * self.SAMPLE_RATE / self.FRAME_SIZE)
        # Pre-roll ring buffer: keep the last ~400 ms of audio at all times.
        # When energy crosses the threshold, prepend this to speech_buffer so
        # Whisper sees the FULL leading word ("do my", "stop this") instead of
        # losing the first 60-100 ms while the threshold detector catches up.
        # 400 ms / 30 ms-frame = ~13 frames.
        from collections import deque as _deque
        PREROLL_FRAMES = int(0.6 * self.SAMPLE_RATE / self.FRAME_SIZE)
        preroll = _deque(maxlen=PREROLL_FRAMES)

        print(f"[voice] Mic stream started. Say 'Halo' followed by a command.", flush=True)

        while self._running:
            try:
                chunk = self._audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            # TTS-aware mic gating
            tts_active = bool(VoiceOutputManager and VoiceOutputManager.is_speaking)
            if tts_active:
                last_tts_end_time = time.time()
                if is_speaking:
                    speech_buffer.clear()
                    is_speaking = False
                    silence_count = 0
                continue
            if (time.time() - last_tts_end_time) < TTS_ECHO_GRACE_SEC:
                if is_speaking:
                    speech_buffer.clear()
                    is_speaking = False
                    silence_count = 0
                continue

            audio_data = chunk.flatten()
            energy = np.abs(audio_data).mean()

            # Read fresh threshold every iteration so GUI slider changes
            # take effect live. Reads are cheap — a dict lookup on settings.
            threshold = (
                _threshold_exclusive()
                if VoiceInputManager.exclusive_mode_active
                else _threshold_normal()
            )

            if energy > threshold:
                silence_count = 0
                if not is_speaking:
                    is_speaking = True
                    # Seed buffer with pre-roll so the first word isn't clipped
                    speech_buffer = list(preroll)
                speech_buffer.append(audio_data)

                if len(speech_buffer) > MAX_SPEECH_FRAMES:
                    is_speaking = False
                    speech_buffer.clear()
            else:
                # Always feed the pre-roll buffer so it's ready when speech starts
                preroll.append(audio_data)
                if is_speaking:
                    silence_count += 1
                    speech_buffer.append(audio_data)

                    if silence_count >= SILENCE_FRAMES_NEEDED:
                        is_speaking = False
                        if len(speech_buffer) > 10:
                            combined = np.concatenate(speech_buffer)
                            text = self._transcribe_audio(combined)
                            if text:
                                text_clean = text.strip()
                                if text_clean:
                                    # TTS echo filter
                                    if VoiceOutputManager and VoiceOutputManager.is_recent_tts_echo(text_clean):
                                        print(f"[voice] dropped TTS echo: {text_clean!r}", flush=True)
                                    else:
                                        print(f"[voice] Heard: '{text_clean}'", flush=True)
                                        self._handle_utterance(text_clean)
                        speech_buffer.clear()
                        silence_count = 0

    # Dictation mode — when the GUI rename dialog opens a mic prompt, it sets
    # a callback here. Next transcript gets routed to the callback instead of
    # the normal command router. Cleared after one use or on Esc.
    _dictation_callback = None

    @classmethod
    def set_dictation_callback(cls, cb):
        """Call with a one-shot function(text: str). Next utterance goes to it."""
        cls._dictation_callback = cb

    @classmethod
    def clear_dictation_callback(cls):
        cls._dictation_callback = None

    def _handle_utterance(self, text: str):
        """Check if utterance contains the wake word or is a session command."""
        text_lower = text.lower()

        import re

        # Dictation intercept — rename dialog is listening for a single phrase
        if VoiceInputManager._dictation_callback is not None:
            cb = VoiceInputManager._dictation_callback
            VoiceInputManager._dictation_callback = None
            try:
                cb(text.strip())
            except Exception as e:
                print(f"[voice] dictation callback error: {e}", flush=True)
            return

        if self.session_active:
            if text.strip() and self.on_command:
                print(f"[voice] >>> Command: '{text.strip()}' <<<", flush=True)
                self.on_command(text.strip())
            return

        wake_match = re.search(r'\b(halo|hello|hey halo|hey hello)\b', text_lower)

        if not wake_match:
            return

        self.session_active = True
        print("[voice] Session activated — no need to say Halo again.", flush=True)

        command_start = wake_match.end()
        command = text[command_start:].strip().strip(",").strip()

        if not command:
            print("[voice] Wake word heard but no command. Listening...", flush=True)
            command = self._record_command()

        if command and self.on_command:
            print(f"[voice] >>> Command: '{command}' <<<", flush=True)
            self.on_command(command)

    def _record_command(self) -> str | None:
        """Record audio until silence, then transcribe via backend."""
        print("[voice] Recording command...")
        command_frames = []
        silence_frames = 0
        max_silence = int(self.SILENCE_TIMEOUT * self.SAMPLE_RATE / self.FRAME_SIZE)
        max_duration = int(10.0 * self.SAMPLE_RATE / self.FRAME_SIZE)  # 10s max

        for _ in range(max_duration):
            if not self._running:
                return None
            try:
                chunk = self._audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            audio_data = chunk.flatten()
            command_frames.append(audio_data)

            is_speech = True
            if self._vad:
                try:
                    pcm_bytes = struct.pack(f"{len(audio_data)}h", *audio_data)
                    is_speech = self._vad.is_speech(pcm_bytes, self.SAMPLE_RATE)
                except Exception:
                    energy = np.abs(audio_data).mean()
                    is_speech = energy > 300
            else:
                energy = np.abs(audio_data).mean()
                is_speech = energy > 300

            if not is_speech:
                silence_frames += 1
            else:
                silence_frames = 0

            if silence_frames >= max_silence and len(command_frames) > 5:
                break

        if not command_frames:
            return None

        combined = np.concatenate(command_frames)
        text = self._transcribe_audio(combined)
        print(f"[voice] Command transcribed: {text}")
        return text

    # ── Audio → backend helpers ──────────────────────────────────────

    def _audio_to_wav_bytes(self, audio: np.ndarray) -> bytes:
        """Package int16 mono PCM into a WAV file in memory."""
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(self.CHANNELS)
            wf.setsampwidth(2)  # int16
            wf.setframerate(self.SAMPLE_RATE)
            wf.writeframes(audio.tobytes())
        return buf.getvalue()

    def _transcribe_audio(self, audio: np.ndarray) -> str | None:
        """Transcribe a PCM audio array by POSTing a WAV to the backend."""
        backend = self._get_backend()
        if backend is None:
            return None

        try:
            wav_bytes = self._audio_to_wav_bytes(audio)
            b64 = base64.b64encode(wav_bytes).decode("ascii")

            init_prompt = ""
            if self.prompt_provider:
                try:
                    init_prompt = self.prompt_provider() or ""
                except Exception as e:
                    print(f"[voice] prompt_provider error: {e}", flush=True)
                    init_prompt = ""

            result = backend.transcribe_audio(
                b64, fmt="wav", prompt=init_prompt, language="en", timeout=15.0
            )
            text = (result or {}).get("text", "").strip()

            # Leakage guard: if the transcript is basically the prompt, drop it
            if text and init_prompt:
                text_norm = text.lower().strip().rstrip(".,!?")
                prompt_norm = init_prompt.lower().strip().rstrip(".,!?")
                # Critical voice commands must NEVER be filtered as prompt leakage
                # even if they're short and happen to appear in the Whisper bias prompt.
                # Otherwise "stop" / "cancel" / "skip" / "halo" get silently dropped.
                _critical_commands = {
                    "stop", "cancel", "skip", "halo", "quit", "shutdown",
                    "next", "goodbye", "pause", "mute",
                }
                is_critical = text_norm in _critical_commands
                if not is_critical and (
                    text_norm == prompt_norm
                    or (len(text_norm) >= 15 and text_norm and text_norm in prompt_norm)
                ):
                    print(f"[voice] dropped prompt leakage: '{text}'", flush=True)
                    return None

            # ── Garbage-transcript filter ────────────────────────────
            # Whisper transcribes EVERYTHING, including 0.5s of background
            # noise. Short / low-content transcripts get interpreted as
            # commands by the LLM and cause hallucinated targets. Drop them.
            if text:
                stripped = text.lower().strip().rstrip(".,!?").strip()
                # Tokenize
                import re as _re
                word_list = _re.findall(r"[a-zA-Z']+", stripped)
                # 1. Empty or 1-word transcripts from short clips — drop
                #    (except "stop" / "cancel" / "halo" which ARE valid)
                if len(word_list) <= 1:
                    keep_single = stripped in ("stop", "cancel", "halo", "next", "skip", "quit", "shutdown", "goodbye")
                    if not keep_single:
                        print(f"[voice] dropped too-short transcript: {text!r}", flush=True)
                        return None
                # 2. Mostly-filler transcripts (e.g. "this,", "that is", "you")
                filler_only = {"this", "that", "you", "the", "a", "an", "and", "um", "uh", "hmm", "oh", "yeah", "yes", "no"}
                non_filler = [w for w in word_list if w.lower() not in filler_only]
                if len(word_list) <= 3 and len(non_filler) == 0:
                    print(f"[voice] dropped filler-only transcript: {text!r}", flush=True)
                    return None

            return text if text else None
        except Exception as e:
            print(f"[voice] Transcription error: {e}", flush=True)
            return None

    def transcribe_file(self, audio_path: str) -> str:
        """Transcribe a local audio/video file — returns concatenated text only."""
        full_text, _ = self.transcribe_file_detailed(audio_path)
        return full_text

    # Groq Whisper has a hard 25 MB file cap. We target this size
    # AFTER encoding but BEFORE base64 (which inflates by ~33%).
    GROQ_MAX_BYTES = 24 * 1024 * 1024  # 24 MB safe margin under 25 MB
    CHUNK_DURATION_SEC = 600  # 10-minute chunks for long tutorials

    def transcribe_file_detailed(self, audio_path: str) -> tuple:
        """Transcribe a local file (mp4/wav/mp3/etc.) and return segment-level timestamps.

        Strategy:
          1. Always re-encode through ffmpeg with an aggressive compression
             profile (opus 24kbps mono 12kHz) — ~180 KB per minute.
          2. If the compressed file still exceeds GROQ_MAX_BYTES (very long
             tutorials), split into CHUNK_DURATION_SEC chunks and transcribe
             each chunk separately, then merge with offset timestamps.
          3. Return (full_text, segments) — segments include timestamps that
             are offset-adjusted across chunks so the video_learner gets a
             single unified timeline.
        """
        backend = self._get_backend()
        if backend is None:
            return ("", [])

        ffmpeg_path = self._resolve_ffmpeg()
        if not ffmpeg_path:
            print("[voice] No ffmpeg available for file transcription", flush=True)
            return ("", [])

        # ── Step 1: probe duration ──────────────────────────────────
        duration = self._probe_duration(audio_path, ffmpeg_path)
        print(f"[voice] audio duration: {duration:.1f}s", flush=True)

        # ── Step 2: try a single-shot encode first ──────────────────
        single_shot = self._encode_to_opus(audio_path, 0, duration, ffmpeg_path)
        if single_shot is None:
            return ("", [])
        single_bytes, single_path = single_shot

        try:
            if len(single_bytes) <= self.GROQ_MAX_BYTES:
                print(f"[voice] single-shot encode: {len(single_bytes) // 1024} KB — sending whole file", flush=True)
                return self._post_and_parse(single_bytes, "ogg", 0.0, backend)

            # Too big — need chunking
            chunk_count = max(1, int((duration + self.CHUNK_DURATION_SEC - 1) // self.CHUNK_DURATION_SEC))
            print(f"[voice] file too large ({len(single_bytes) // (1024*1024)} MB) — splitting into {chunk_count} chunks of {self.CHUNK_DURATION_SEC}s", flush=True)
        finally:
            try:
                os.unlink(single_path)
            except OSError:
                pass

        # ── Step 3: chunked transcription ───────────────────────────
        all_text_parts = []
        all_segments = []
        chunk_idx = 0
        offset = 0.0

        while offset < duration:
            chunk_duration = min(self.CHUNK_DURATION_SEC, duration - offset)
            print(f"[voice] chunk {chunk_idx + 1}: offset={offset:.1f}s dur={chunk_duration:.1f}s", flush=True)
            encoded = self._encode_to_opus(audio_path, offset, chunk_duration, ffmpeg_path)
            if encoded is None:
                print(f"[voice] chunk {chunk_idx + 1} encode failed — skipping", flush=True)
                offset += chunk_duration
                chunk_idx += 1
                continue
            chunk_bytes, chunk_path = encoded
            try:
                if len(chunk_bytes) > self.GROQ_MAX_BYTES:
                    # Chunk still too big — re-encode this chunk at even lower bitrate
                    print(f"[voice] chunk {chunk_idx + 1} still too big, lowering bitrate", flush=True)
                    try:
                        os.unlink(chunk_path)
                    except OSError:
                        pass
                    encoded = self._encode_to_opus(
                        audio_path, offset, chunk_duration, ffmpeg_path, bitrate="12k"
                    )
                    if encoded is None:
                        offset += chunk_duration
                        chunk_idx += 1
                        continue
                    chunk_bytes, chunk_path = encoded

                chunk_text, chunk_segments = self._post_and_parse(chunk_bytes, "ogg", offset, backend)
                if chunk_text:
                    all_text_parts.append(chunk_text)
                if chunk_segments:
                    all_segments.extend(chunk_segments)
            finally:
                try:
                    os.unlink(chunk_path)
                except OSError:
                    pass

            offset += chunk_duration
            chunk_idx += 1

        full_text = " ".join(all_text_parts).strip()
        return (full_text, all_segments)

    def _probe_duration(self, audio_path: str, ffmpeg_path: str) -> float:
        """Return audio duration in seconds. Uses ffmpeg (ffprobe isn't bundled)."""
        try:
            import subprocess
            # ffmpeg prints duration to stderr when run with just -i
            result = subprocess.run(
                [ffmpeg_path, "-hide_banner", "-i", audio_path],
                capture_output=True, text=True, timeout=10
            )
            # Look for "Duration: HH:MM:SS.MS" in stderr
            import re as _re
            m = _re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", result.stderr)
            if m:
                h, mm, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
                return h * 3600 + mm * 60 + s
        except Exception as e:
            print(f"[voice] duration probe failed: {e}", flush=True)
        return 0.0

    def _encode_to_opus(self, audio_path: str, start_sec: float, duration_sec: float,
                        ffmpeg_path: str, bitrate: str = "24k") -> "tuple | None":
        """Encode a slice of audio to opus (ogg container). Returns (bytes, tmp_path)
        or None on failure. Opus at 24kbps mono 12kHz is ~180 KB per minute —
        5× smaller than mp3 at equivalent intelligibility for speech."""
        import subprocess
        tmp = tempfile.NamedTemporaryFile(suffix=".ogg", delete=False).name
        try:
            cmd = [
                ffmpeg_path,
                "-hide_banner", "-loglevel", "error",
                "-ss", f"{start_sec:.3f}",
                "-t", f"{duration_sec:.3f}",
                "-i", audio_path,
                "-vn",
                "-ac", "1",
                "-ar", "12000",
                "-c:a", "libopus",
                "-b:a", bitrate,
                "-application", "voip",  # optimize for speech
                "-y",
                tmp,
            ]
            subprocess.run(
                cmd, check=True, timeout=180,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            with open(tmp, "rb") as f:
                data = f.read()
            if len(data) < 100:
                # Empty encode — something went wrong
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                return None
            return (data, tmp)
        except subprocess.CalledProcessError as e:
            print(f"[voice] opus encode failed: {e}", flush=True)
            # Fall back to mp3 encoding if opus isn't available in this ffmpeg build
            return self._encode_to_mp3_fallback(audio_path, start_sec, duration_sec, ffmpeg_path, tmp)
        except Exception as e:
            print(f"[voice] encode error: {e}", flush=True)
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return None

    def _encode_to_mp3_fallback(self, audio_path: str, start_sec: float,
                                 duration_sec: float, ffmpeg_path: str, old_tmp: str):
        """Fallback if libopus isn't available. mp3 at 32kbps mono 12kHz
        is ~240 KB per minute — still much smaller than the old 64k mp3."""
        import subprocess
        try:
            os.unlink(old_tmp)
        except OSError:
            pass
        tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False).name
        try:
            cmd = [
                ffmpeg_path,
                "-hide_banner", "-loglevel", "error",
                "-ss", f"{start_sec:.3f}",
                "-t", f"{duration_sec:.3f}",
                "-i", audio_path,
                "-vn",
                "-ac", "1",
                "-ar", "12000",
                "-b:a", "32k",
                "-y",
                tmp,
            ]
            subprocess.run(
                cmd, check=True, timeout=180,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            with open(tmp, "rb") as f:
                data = f.read()
            if len(data) < 100:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                return None
            return (data, tmp)
        except Exception as e:
            print(f"[voice] mp3 fallback encode failed: {e}", flush=True)
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return None

    def _post_and_parse(self, audio_bytes: bytes, fmt: str, time_offset: float, backend) -> tuple:
        """POST one chunk to the backend and return (text, offset-adjusted segments)."""
        b64 = base64.b64encode(audio_bytes).decode("ascii")
        # Opus in ogg container reports as 'ogg' — backend's Groq endpoint
        # treats fmt as a hint for filename, the actual file content is what matters
        result = backend.transcribe_audio(
            b64, fmt=fmt, prompt="", language="en", timeout=180.0
        )
        text = (result or {}).get("text", "").strip()
        segments = (result or {}).get("segments", []) or []
        # Offset segment timestamps for chunked transcription
        if time_offset > 0 and segments:
            for seg in segments:
                seg["start"] = float(seg.get("start", 0)) + time_offset
                seg["end"] = float(seg.get("end", 0)) + time_offset
        return (text, segments)

    @staticmethod
    def _resolve_ffmpeg() -> str:
        """Find the ffmpeg binary. Tries imageio-ffmpeg first (bundled)."""
        try:
            import imageio_ffmpeg
            path = imageio_ffmpeg.get_ffmpeg_exe()
            if path and os.path.exists(path):
                return path
        except Exception:
            pass
        return "ffmpeg"
