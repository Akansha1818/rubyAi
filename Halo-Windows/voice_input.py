"""Voice input using faster-whisper with wake word detection and VAD."""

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

# Conditional imports with graceful fallback
try:
    import webrtcvad
    HAS_VAD = True
except ImportError:
    HAS_VAD = False

try:
    from faster_whisper import WhisperModel
    HAS_WHISPER = True
except ImportError:
    HAS_WHISPER = False


def get_model_dir() -> str:
    """Get the directory for storing whisper models."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
        return os.path.join(base, "Halo", "models")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
        return os.path.join(base, "Halo", "models")


class VoiceInputManager:
    """Manages always-on microphone listening with wake word detection."""

    SAMPLE_RATE = 16000
    CHANNELS = 1
    FRAME_DURATION_MS = 30  # webrtcvad frame size
    FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)
    WAKE_PHRASE = "halo"
    SILENCE_TIMEOUT = 1.5  # seconds of silence before ending command — long enough to survive "um" pauses

    # Class-level flag — set to True by app.py during exclusive modes
    # (recording, video learning) so the mic loop raises its energy
    # threshold and only captures LOUD, direct-into-mic speech. This
    # filters out ambient video/tutorial audio leaking through the speakers.
    exclusive_mode_active: bool = False

    def __init__(self, on_command=None, prompt_provider=None):
        self.on_command = on_command
        # Callable returning a string — smart Whisper prompt rebuilt per call.
        # When None, no initial_prompt is passed (legacy behavior).
        self.prompt_provider = prompt_provider
        self._running = False
        self._stream = None
        self._thread = None
        self._audio_queue = queue.Queue()
        self._model = None
        self._model_loaded = False
        self._model_lock = threading.Lock()  # serialize live-mic vs file transcribes
        self.session_active = False  # True after wake word — stays active

        # VAD
        self._vad = None
        if HAS_VAD:
            self._vad = webrtcvad.Vad(2)  # aggressiveness 0-3

    def _ensure_model(self):
        """Lazy-load the whisper model (downloads on first run)."""
        if self._model_loaded:
            return
        self._model_loaded = True
        if HAS_WHISPER:
            model_dir = get_model_dir()
            os.makedirs(model_dir, exist_ok=True)
            try:
                print("[voice] Loading Whisper model (first run downloads ~500MB)...", flush=True)
                self._model = WhisperModel(
                    "small",
                    device="cpu",
                    compute_type="int8",
                    download_root=model_dir,
                )
                print("[voice] Whisper model loaded")
            except Exception as e:
                print(f"[voice] Failed to load Whisper model: {e}")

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
        self._ensure_model()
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

        # Speech detection approach:
        # 1. Collect audio while someone is speaking (energy > threshold)
        # 2. When silence detected (1.5s), transcribe the whole utterance
        # 3. Check if it starts with wake word "halo"
        # This avoids cutting speech mid-sentence

        speech_buffer = []
        silence_count = 0
        is_speaking = False
        ENERGY_THRESHOLD_NORMAL = 800   # normal listening — direct speech only
        ENERGY_THRESHOLD_EXCLUSIVE = 2200  # during recording/learning — MUCH higher
                                            # so only loud, direct-into-mic speech
                                            # triggers (ambient video audio is below this)
        SILENCE_FRAMES_NEEDED = int(1.5 * self.SAMPLE_RATE / self.FRAME_SIZE)  # 1.5s silence — don't cut off mid-thought
        MAX_SPEECH_FRAMES = int(15.0 * self.SAMPLE_RATE / self.FRAME_SIZE)  # 15s max

        print(f"[voice] Mic stream started. Say 'Halo' followed by a command.", flush=True)

        # Lazy import to avoid circular dependency
        try:
            from voice_output import VoiceOutputManager
        except ImportError:
            VoiceOutputManager = None

        # Grace period after TTS finishes — mic is briefly suppressed to
        # let room acoustics/speaker echo die down before we re-arm.
        TTS_ECHO_GRACE_SEC = 0.8
        last_tts_end_time = 0.0

        while self._running:
            try:
                chunk = self._audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            # TTS-aware mic gating: if Halo is currently speaking OR just
            # finished speaking, drop the audio chunk instead of buffering it.
            # This prevents the speaker-to-mic feedback loop where Halo
            # transcribes its own TTS output.
            tts_active = bool(VoiceOutputManager and VoiceOutputManager.is_speaking)
            if tts_active:
                last_tts_end_time = time.time()
                # Discard any in-progress buffer — it's contaminated with TTS audio
                if is_speaking:
                    speech_buffer.clear()
                    is_speaking = False
                    silence_count = 0
                continue
            if (time.time() - last_tts_end_time) < TTS_ECHO_GRACE_SEC:
                # Grace window right after TTS — keep discarding
                if is_speaking:
                    speech_buffer.clear()
                    is_speaking = False
                    silence_count = 0
                continue

            audio_data = chunk.flatten()
            energy = np.abs(audio_data).mean()

            # Pick threshold based on whether an exclusive mode is active.
            # During recording/learning we demand much louder input so
            # ambient video audio bleeding through speakers gets ignored.
            threshold = (
                ENERGY_THRESHOLD_EXCLUSIVE
                if VoiceInputManager.exclusive_mode_active
                else ENERGY_THRESHOLD_NORMAL
            )

            if energy > threshold:
                # Sound detected
                silence_count = 0
                if not is_speaking:
                    is_speaking = True
                    speech_buffer = []  # start fresh
                speech_buffer.append(audio_data)

                # Safety: don't buffer forever
                if len(speech_buffer) > MAX_SPEECH_FRAMES:
                    is_speaking = False
                    speech_buffer.clear()
            elif is_speaking:
                # Silence while we were speaking
                silence_count += 1
                speech_buffer.append(audio_data)  # keep a bit of trailing silence

                if silence_count >= SILENCE_FRAMES_NEEDED:
                    # Done speaking — transcribe the whole thing
                    is_speaking = False
                    if len(speech_buffer) > 10:  # at least ~300ms of audio
                        combined = np.concatenate(speech_buffer)
                        text = self._transcribe_audio(combined)
                        if text:
                            text_clean = text.strip()
                            if text_clean:
                                # TTS echo filter — if this is a fragment
                                # of something Halo just said out loud,
                                # drop it silently (speaker-to-mic bleed).
                                if VoiceOutputManager and VoiceOutputManager.is_recent_tts_echo(text_clean):
                                    print(f"[voice] dropped TTS echo: {text_clean!r}", flush=True)
                                else:
                                    print(f"[voice] Heard: '{text_clean}'", flush=True)
                                    self._handle_utterance(text_clean)
                    speech_buffer.clear()
                    silence_count = 0

    def _handle_utterance(self, text: str):
        """Check if utterance contains the wake word or is a session command."""
        text_lower = text.lower()

        import re

        if self.session_active:
            # Session is active — pass everything directly as a command
            # No wake word needed
            if text.strip() and self.on_command:
                print(f"[voice] >>> Command: '{text.strip()}' <<<", flush=True)
                self.on_command(text.strip())
            return

        # Not in session — look for wake word
        # Whisper often transcribes "halo" as "hello" — accept both
        wake_match = re.search(r'\b(halo|hello|hey halo|hey hello)\b', text_lower)

        if not wake_match:
            return  # Not a wake word — ignore

        # Activate session
        self.session_active = True
        print("[voice] Session activated — no need to say Halo again.", flush=True)

        # Extract the command part (everything after "halo"/"hello")
        command_start = wake_match.end()
        command = text[command_start:].strip().strip(",").strip()

        if not command:
            print("[voice] Wake word heard but no command. Listening...", flush=True)
            # Record a follow-up command
            command = self._record_command()

        if command and self.on_command:
            print(f"[voice] >>> Command: '{command}' <<<", flush=True)
            self.on_command(command)

    def _record_command(self) -> str | None:
        """Record audio until silence, then transcribe."""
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

            # Check if this frame is silence using VAD or energy
            is_speech = True
            if self._vad:
                try:
                    pcm_bytes = struct.pack(f"{len(audio_data)}h", *audio_data)
                    is_speech = self._vad.is_speech(pcm_bytes, self.SAMPLE_RATE)
                except Exception:
                    # Fallback to energy detection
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

    def transcribe_file(self, audio_path: str) -> str:
        """Transcribe a local audio/video file — returns concatenated text only."""
        full_text, _ = self.transcribe_file_detailed(audio_path)
        return full_text

    def transcribe_file_detailed(self, audio_path: str) -> tuple:
        """Transcribe and also return segment-level timestamps.

        Returns (full_text, segments) where segments is a list of
        {"start": float, "end": float, "text": str} dicts.
        Never raises — on error returns ("", []).
        """
        self._ensure_model()
        if not self._model:
            return ("", [])
        # Hold the lock so live-mic transcribes don't race with this one
        with self._model_lock:
            try:
                seg_iter, _ = self._model.transcribe(audio_path, language="en")
                segments = []
                parts = []
                for seg in seg_iter:
                    text = seg.text.strip()
                    parts.append(text)
                    segments.append({
                        "start": float(seg.start),
                        "end": float(seg.end),
                        "text": text,
                    })
                return (" ".join(parts).strip(), segments)
            except Exception as e:
                print(f"[voice] transcribe_file error: {e}", flush=True)
                return ("", [])

    def _transcribe_audio(self, audio: np.ndarray) -> str | None:
        """Transcribe audio using faster-whisper."""
        if not self._model:
            return None

        try:
            # Write to temp wav file
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                tmppath = f.name
                with wave.open(f, "wb") as wf:
                    wf.setnchannels(self.CHANNELS)
                    wf.setsampwidth(2)  # int16
                    wf.setframerate(self.SAMPLE_RATE)
                    wf.writeframes(audio.tobytes())

            # Build smart prompt from the provider (current app + routines + learned words).
            # Word-list form — never a sentence — to prevent Whisper from parroting it.
            init_prompt = None
            if self.prompt_provider:
                try:
                    init_prompt = self.prompt_provider()
                except Exception as e:
                    print(f"[voice] prompt_provider error: {e}", flush=True)
                    init_prompt = None

            if init_prompt:
                segments, _ = self._model.transcribe(
                    tmppath, language="en", initial_prompt=init_prompt
                )
            else:
                segments, _ = self._model.transcribe(tmppath, language="en")

            text = " ".join(seg.text for seg in segments).strip()

            # Leakage guard: if Whisper parroted the prompt back, drop the transcript.
            if text and init_prompt:
                text_norm = text.lower().strip().rstrip(".,!?")
                prompt_norm = init_prompt.lower().strip().rstrip(".,!?")
                if text_norm == prompt_norm or text_norm in prompt_norm:
                    print(f"[voice] dropped prompt leakage: '{text}'", flush=True)
                    text = ""

            try:
                os.unlink(tmppath)
            except OSError:
                pass

            return text if text else None
        except Exception as e:
            print(f"[voice] Transcription error: {e}")
            return None
