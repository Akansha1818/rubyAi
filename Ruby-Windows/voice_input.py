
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

try:
    import webrtcvad
    HAS_VAD = True
except ImportError:
    HAS_VAD = False

class VoiceInputManager:

    SAMPLE_RATE = 16000
    CHANNELS = 1
    FRAME_DURATION_MS = 30
    FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)
    WAKE_PHRASE = "ruby"
    SILENCE_TIMEOUT = 1.5

    exclusive_mode_active: bool = False

    def __init__(self, on_command=None, prompt_provider=None, backend=None):
        self.on_command = on_command
        self.prompt_provider = prompt_provider
        self._backend = backend
        self._running = False
        self._stream = None
        self._thread = None
        self._audio_queue = queue.Queue()
        self.session_active = False

        self._vad = None
        if HAS_VAD:
            self._vad = webrtcvad.Vad(2)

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
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._thread.start()
        print("[voice] Listening started")

    def stop(self):
        self._running = False
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        print("[voice] Listening stopped")

    def _audio_callback(self, indata, frames, time_info, status):
        if status:
            print(f"[voice] Audio status: {status}")
        self._audio_queue.put(indata.copy())

    def _listen_loop(self):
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

        try:
            from voice_output import VoiceOutputManager
        except ImportError:
            VoiceOutputManager = None

        TTS_ECHO_GRACE_SEC = 0.3
        last_tts_end_time = 0.0

        speech_buffer = []
        silence_count = 0
        is_speaking = False
        try:
            from settings import settings as _settings
        except ImportError:
            _settings = None
        def _threshold_normal():
            return _settings.get("mic_threshold_normal", 450) if _settings else 450
        def _threshold_exclusive():
            return _settings.get("mic_threshold_exclusive", 1800) if _settings else 1800
        ENERGY_THRESHOLD_NORMAL = _threshold_normal()
        ENERGY_THRESHOLD_EXCLUSIVE = _threshold_exclusive()
        SILENCE_FRAMES_NEEDED = int(1.5 * self.SAMPLE_RATE / self.FRAME_SIZE)
        MAX_SPEECH_FRAMES = int(15.0 * self.SAMPLE_RATE / self.FRAME_SIZE)
        from collections import deque as _deque
        PREROLL_FRAMES = int(0.6 * self.SAMPLE_RATE / self.FRAME_SIZE)
        preroll = _deque(maxlen=PREROLL_FRAMES)

        print(f"[voice] Mic stream started. Say 'Ruby' followed by a command.", flush=True)

        while self._running:
            try:
                chunk = self._audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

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

            threshold = (
                _threshold_exclusive()
                if VoiceInputManager.exclusive_mode_active
                else _threshold_normal()
            )

            if energy > threshold:
                silence_count = 0
                if not is_speaking:
                    is_speaking = True
                    speech_buffer = list(preroll)
                speech_buffer.append(audio_data)

                if len(speech_buffer) > MAX_SPEECH_FRAMES:
                    is_speaking = False
                    speech_buffer.clear()
            else:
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
                                    if VoiceOutputManager and VoiceOutputManager.is_recent_tts_echo(text_clean):
                                        print(f"[voice] dropped TTS echo: {text_clean!r}", flush=True)
                                    else:
                                        print(f"[voice] Heard: '{text_clean}'", flush=True)
                                        self._handle_utterance(text_clean)
                        speech_buffer.clear()
                        silence_count = 0

    _dictation_callback = None

    @classmethod
    def set_dictation_callback(cls, cb):
        cls._dictation_callback = cb

    @classmethod
    def clear_dictation_callback(cls):
        cls._dictation_callback = None

    def _handle_utterance(self, text: str):
        text_lower = text.lower()

        import re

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

        wake_match = re.search(r'\b(ruby|hey ruby)\b', text_lower)

        if not wake_match:
            return

        self.session_active = True
        print("[voice] Session activated — no need to say Ruby again.", flush=True)

        command_start = wake_match.end()
        command = text[command_start:].strip().strip(",").strip()

        if not command:
            print("[voice] Wake word heard but no command. Listening...", flush=True)
            command = self._record_command()

        if command and self.on_command:
            print(f"[voice] >>> Command: '{command}' <<<", flush=True)
            self.on_command(command)

    def _record_command(self) -> str | None:
        print("[voice] Recording command...")
        command_frames = []
        silence_frames = 0
        max_silence = int(self.SILENCE_TIMEOUT * self.SAMPLE_RATE / self.FRAME_SIZE)
        max_duration = int(10.0 * self.SAMPLE_RATE / self.FRAME_SIZE)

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

    def _audio_to_wav_bytes(self, audio: np.ndarray) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(self.CHANNELS)
            wf.setsampwidth(2)
            wf.setframerate(self.SAMPLE_RATE)
            wf.writeframes(audio.tobytes())
        return buf.getvalue()

    def _transcribe_audio(self, audio: np.ndarray) -> str | None:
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

            if text and init_prompt:
                text_norm = text.lower().strip().rstrip(".,!?")
                prompt_norm = init_prompt.lower().strip().rstrip(".,!?")
                _critical_commands = {
                    "stop", "cancel", "skip", "ruby", "quit", "shutdown",
                    "next", "goodbye", "pause", "mute",
                }
                is_critical = text_norm in _critical_commands
                if not is_critical and (
                    text_norm == prompt_norm
                    or (len(text_norm) >= 15 and text_norm and text_norm in prompt_norm)
                ):
                    print(f"[voice] dropped prompt leakage: '{text}'", flush=True)
                    return None

            if text:
                stripped = text.lower().strip().rstrip(".,!?").strip()
                import re as _re
                word_list = _re.findall(r"[a-zA-Z']+", stripped)
                if len(word_list) <= 1:
                    keep_single = stripped in ("stop", "cancel", "ruby", "next", "skip", "quit", "shutdown", "goodbye")
                    if not keep_single:
                        print(f"[voice] dropped too-short transcript: {text!r}", flush=True)
                        return None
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
        full_text, _ = self.transcribe_file_detailed(audio_path)
        return full_text

    GROQ_MAX_BYTES = 24 * 1024 * 1024
    CHUNK_DURATION_SEC = 600

    def transcribe_file_detailed(self, audio_path: str) -> tuple:
        backend = self._get_backend()
        if backend is None:
            return ("", [])

        ffmpeg_path = self._resolve_ffmpeg()
        if not ffmpeg_path:
            print("[voice] No ffmpeg available for file transcription", flush=True)
            return ("", [])

        duration = self._probe_duration(audio_path, ffmpeg_path)
        print(f"[voice] audio duration: {duration:.1f}s", flush=True)

        single_shot = self._encode_to_opus(audio_path, 0, duration, ffmpeg_path)
        if single_shot is None:
            return ("", [])
        single_bytes, single_path = single_shot

        try:
            if len(single_bytes) <= self.GROQ_MAX_BYTES:
                print(f"[voice] single-shot encode: {len(single_bytes) // 1024} KB — sending whole file", flush=True)
                return self._post_and_parse(single_bytes, "ogg", 0.0, backend)

            chunk_count = max(1, int((duration + self.CHUNK_DURATION_SEC - 1) // self.CHUNK_DURATION_SEC))
            print(f"[voice] file too large ({len(single_bytes) // (1024*1024)} MB) — splitting into {chunk_count} chunks of {self.CHUNK_DURATION_SEC}s", flush=True)
        finally:
            try:
                os.unlink(single_path)
            except OSError:
                pass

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
        try:
            import subprocess
            result = subprocess.run(
                [ffmpeg_path, "-hide_banner", "-i", audio_path],
                capture_output=True, text=True, timeout=10
            )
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
                "-application", "voip",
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
        except subprocess.CalledProcessError as e:
            print(f"[voice] opus encode failed: {e}", flush=True)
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
        b64 = base64.b64encode(audio_bytes).decode("ascii")
        result = backend.transcribe_audio(
            b64, fmt=fmt, prompt="", language="en", timeout=180.0
        )
        text = (result or {}).get("text", "").strip()
        segments = (result or {}).get("segments", []) or []
        if time_offset > 0 and segments:
            for seg in segments:
                seg["start"] = float(seg.get("start", 0)) + time_offset
                seg["end"] = float(seg.get("end", 0)) + time_offset
        return (text, segments)

    @staticmethod
    def _resolve_ffmpeg() -> str:
        try:
            import imageio_ffmpeg
            path = imageio_ffmpeg.get_ffmpeg_exe()
            if path and os.path.exists(path):
                return path
        except Exception:
            pass
        return "ffmpeg"
