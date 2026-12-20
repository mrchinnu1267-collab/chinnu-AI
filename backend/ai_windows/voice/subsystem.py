from __future__ import annotations

from collections import deque
import difflib
import ipaddress
import math
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Literal, Optional
from urllib.parse import urlparse

import httpx
import numpy as np
import sounddevice as sd
import speech_recognition as sr

from ai_windows.voice.speaker import SpeakerVerifier


VoiceState = Literal["idle", "listening", "thinking", "speaking"]

SUPPORTED_LANGUAGES = [
    {"code": "auto", "name": "Auto-Detect (Multilingual)"},
    {"code": "en-IN", "name": "English (India)"},
    {"code": "en-US", "name": "English (US)"},
    {"code": "te-IN", "name": "Telugu (తెలుగు)"},
    {"code": "hi-IN", "name": "Hindi (हिन्दी)"},
    {"code": "ta-IN", "name": "Tamil (தமிழ்)"},
    {"code": "kn-IN", "name": "Kannada (ಕನ್ನಡ)"},
    {"code": "ml-IN", "name": "Malayalam (മലയാളം)"},
    {"code": "es-ES", "name": "Spanish"},
    {"code": "fr-FR", "name": "French"},
]

WAKE_RESPONSES = {
    "en": "How can I help you?",
    "te": "చెప్పండి, నేను మీకు ఎలా సహాయం చేయగలను?",
    "hi": "बोलिए, मैं आपकी क्या मदद कर सकती हूँ?",
    "ta": "சொல்லுங்கள், நான் உங்களுக்கு எப்படி உதவ முடியும்?",
}


def detect_language(text: str) -> str:
    """Detect spoken/written language from Unicode script or common transliterated markers."""
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    low = text.lower()
    if any(w in low for w in ("cheyi", "chey", "telugu", "ela", "kavali", "chudu", "open cheyi", "avunu", "vaddu", "ledu")):
        return "te"
    if any(w in low for w in ("kholo", "chalao", "likho", "karo", "hindi", "kya", "kaise")):
        return "hi"
    if any(w in low for w in ("pannu", "tamil", "epdi")):
        return "ta"
    return "en"


@dataclass
class VoiceConfig:
    assistant_name: str = "Chinnu"
    wake_word_enabled: bool = True
    language: str = "auto"
    stt_backend: str = "faster-whisper"
    whisper_url: str = "http://127.0.0.1:8080/inference"
    tts_backend: str = "windows-sapi"
    tts_rate: int = 1
    tts_volume: int = 95
    live_mode_active: bool = False
    cloud_disclosure_acked: bool = False


class ChinnuWakeListener:
    """Continuous Windows microphone listener using sounddevice + SpeechRecognition.

    Streams real-time RMS audio levels for animated UI dots, detects speech segments
    via energy VAD, and triggers Google-Assistant-style wake responses for 'Chinnu'.
    """

    WAKE_VARIANTS = (
        "hey chinnu",
        "hi chinnu",
        "hello chinnu",
        "ok chinnu",
        "okay chinnu",
        "chinnu",
        "china",
        "shinnu",
        "chinna",
        "cheenu",
        "chinu",
        "chenu",
        "chino",
        "shinu",
        "sheenu",
        "chin new",
        "chin no",
        "she knew",
        "jinnu",
        "jinu",
        "chennu",
        "tinu",
    )

    @classmethod
    def _strip_wake_word(cls, text: str) -> tuple[bool, str]:
        low = re.sub(r"[^\w\s]", " ", text.lower())
        low = re.sub(r"\s+", " ", low).strip()
        for v in sorted(cls.WAKE_VARIANTS, key=len, reverse=True):
            if low == v:
                return True, ""
            if low.startswith(v + " "):
                return True, low[len(v) + 1:].strip()
            pos = low.find(" " + v + " ")
            if pos != -1:
                return True, (low[:pos] + " " + low[pos + len(v) + 2:]).strip()
            if low.endswith(" " + v):
                return True, low[: -(len(v) + 1)].strip()
        # Phonetic fuzzy check on each word (handles accent variations of 'Chinnu')
        words = re.findall(r"[a-zA-Z]+", low)
        for w in words:
            if len(w) >= 4 and difflib.SequenceMatcher(None, w, "chinnu").ratio() >= 0.64:
                cleaned = re.sub(rf"\b{re.escape(w)}\b", "", low, count=1).strip(" ,.!?:;")
                cleaned = re.sub(r"^(hey|hi|hello|ok|okay)\b[\s,]*", "", cleaned).strip(" ,.!?:;")
                return True, cleaned
        return False, text.strip()

    def __init__(
        self,
        on_command: Callable[[str, str], None],
        on_wake: Callable[[str], None],
        on_level: Callable[[float], None],
        language_getter: Optional[Callable[[], str]] = None,
        is_speaking_getter: Optional[Callable[[], bool]] = None,
        speaker_verifier: Optional[SpeakerVerifier] = None,
    ) -> None:
        self.on_command = on_command
        self.on_wake = on_wake
        self.on_level = on_level
        self.language_getter = language_getter or (lambda: "auto")
        self.is_speaking_getter = is_speaking_getter or (lambda: False)
        self.speaker_verifier = speaker_verifier or SpeakerVerifier()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._audio_q: queue.Queue[bytes] = queue.Queue(maxsize=200)
        self._recognizer = sr.Recognizer()
        self.last_heard: str = ""
        self.last_reject_reason: str = ""
        self.last_source: str = "voice"
        self.last_speaker_confidence: float = 1.0
        self.last_speaker_verified: bool = True
        self.noise_floor: float = 0.005
        self.error: Optional[str] = None
        self.awaiting_command_until: float = 0.0
        self._last_cmd_text: str = ""
        self._last_cmd_ts: float = 0.0
        self._turn_lock = threading.Lock()
        self.pending_confirmation: Optional[dict[str, object]] = None
        self.confirm_deadline: float = 0.0
        self.confirm_attempts: int = 0
        self._confirm_timer: Optional[threading.Timer] = None
        self.on_confirm_reply: Optional[Callable[[str, bool, str], None]] = None

    def start(self) -> bool:
        if self._running:
            return True
        self._running = True
        self.error = None
        self._thread = threading.Thread(target=self._capture_and_recognize_loop, daemon=True)
        self._thread.start()
        return True

    def _capture_and_recognize_loop(self) -> None:
        target_sr = 16000
        try:
            dev_info = sd.query_devices(kind="input")
            native_sr = int(dev_info.get("default_samplerate") or 16000)
            native_ch = max(1, min(2, int(dev_info.get("max_input_channels") or 1)))
        except Exception:
            native_sr, native_ch = 16000, 1

        blocksize = max(160, int(native_sr * 0.1))  # 100ms native chunks
        g = math.gcd(target_sr, native_sr)
        up, down = target_sr // g, native_sr // g

        def _callback(indata: np.ndarray, frames: int, time_info: object, status: object) -> None:
            if not self._running:
                return
            try:
                self._audio_q.put_nowait(indata.copy())
            except queue.Full:
                pass

        while self._running:
            try:
                with sd.InputStream(
                    samplerate=native_sr,
                    channels=native_ch,
                    dtype="int16",
                    blocksize=blocksize,
                    callback=_callback,
                ):
                    speech_buf: list[bytes] = []
                    pre_roll: deque[bytes] = deque(maxlen=7)  # 700ms pre-roll restores "Hey Chinnu"
                    in_speech = False
                    silence_chunks = 0
                    speech_threshold = 0.009

                    while self._running:
                        try:
                            raw_arr = self._audio_q.get(timeout=0.25)
                        except queue.Empty:
                            continue

                        # Downmix to mono & explicitly resample native_sr -> 16000 Hz
                        mono_f32 = raw_arr.astype(np.float32).mean(axis=1) if raw_arr.ndim > 1 else raw_arr.astype(np.float32)
                        if native_sr != target_sr:
                            from scipy.signal import resample_poly
                            samples = resample_poly(mono_f32, up, down).astype(np.float32) / 32768.0
                        else:
                            samples = mono_f32 / 32768.0
                        samples = np.clip(samples, -1.0, 1.0)
                        chunk = (samples * 32767.0).astype(np.int16).tobytes()

                        # Echo avoidance: ignore mic while Chinnu is speaking
                        if self.is_speaking_getter():
                            speech_buf.clear()
                            pre_roll.clear()
                            in_speech = False
                            self.on_level(0.0)
                            continue

                        # High-pass pre-emphasis reduces low-frequency fan/cooling hum
                        filtered = np.append(samples[0], samples[1:] - 0.95 * samples[:-1])
                        rms = float(np.sqrt(np.mean(filtered * filtered)))
                        if not in_speech:
                            self.noise_floor = 0.95 * self.noise_floor + 0.05 * rms
                            pre_roll.append(chunk)
                        speech_threshold = max(0.009, self.noise_floor * 1.6)
                        level = min(1.0, rms * 10.0)
                        self.on_level(level)

                        if rms > speech_threshold:
                            if not in_speech:
                                speech_buf = list(pre_roll)
                            in_speech = True
                            silence_chunks = 0
                            speech_buf.append(chunk)
                            if len(speech_buf) > 150:  # cap ~15s utterance
                                self._process_segment(b"".join(speech_buf), target_sr)
                                speech_buf.clear()
                                in_speech = False
                        elif in_speech:
                            speech_buf.append(chunk)
                            silence_chunks += 1
                            if silence_chunks >= 7:  # ~700ms pause after full command
                                if len(speech_buf) >= 4:
                                    self._process_segment(b"".join(speech_buf), target_sr)
                                speech_buf.clear()
                                in_speech = False
                                silence_chunks = 0
            except Exception as exc:
                self.error = str(exc)
                time.sleep(1.5)

    @staticmethod
    def _looks_like_repetition(text: str) -> bool:
        words = text.lower().split()
        if len(words) < 6:
            return False
        for n in (2, 3, 4):
            for i in range(len(words) - 2 * n + 1):
                if tuple(words[i : i + n]) == tuple(words[i + n : i + 2 * n]):
                    return True
        most_common = max(set(words), key=words.count)
        return words.count(most_common) > len(words) * 0.6

    def _process_segment(self, raw_pcm: bytes, samplerate: int) -> None:
        if not self._turn_lock.acquire(blocking=False):
            return
        try:
            sv = self.speaker_verifier.verify(raw_pcm, samplerate=samplerate)
            self.last_speaker_confidence = sv.confidence
            self.last_speaker_verified = sv.verified
            if sv.enrolled and not sv.verified:
                return
            lang_cfg = self.language_getter()
            lang_arg = None if lang_cfg == "auto" else lang_cfg.split("-")[0]
            try:
                from faster_whisper import WhisperModel
                if not hasattr(self, "_fw_model") or self._fw_model is None:
                    from pathlib import Path
                    bundled_base = None
                    for root in (
                        Path(sys.executable).resolve().parent.parent / "models" / "whisper" / "base",
                        Path(sys.executable).resolve().parent / "models" / "whisper" / "base",
                        Path(getattr(sys, "_MEIPASS", ".")) / "models" / "whisper" / "base",
                    ):
                        if (root / "model.bin").exists():
                            bundled_base = str(root)
                            break
                    self._fw_model = WhisperModel(bundled_base or "base", device="cpu", compute_type="int8")
                audio_f32 = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
                segments, _info = self._fw_model.transcribe(
                    audio_f32,
                    language=lang_arg,
                    beam_size=2,
                    best_of=1,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    without_timestamps=True,
                    vad_filter=False,
                    no_speech_threshold=0.6,
                    compression_ratio_threshold=2.4,
                    log_prob_threshold=-1.0,
                    hotwords="Chinnu, Calculator, Chrome, Excel, Notepad, YouTube, Settings",
                )
                chosen = " ".join(s.text.strip() for s in segments).strip()
                if chosen and not self._looks_like_repetition(chosen):
                    self.last_heard = chosen
                    self._handle_utterance(chosen)
            except Exception as exc:
                self.error = str(exc)
        finally:
            self._turn_lock.release()

    def _dispatch_once(self, cmd: str, lang: str) -> None:
        norm = cmd.strip().lower()
        now = time.time()
        if norm == self._last_cmd_text and (now - self._last_cmd_ts) < 3.5:
            self.last_reject_reason = "duplicate_command"
            return
        self._last_cmd_text = norm
        self._last_cmd_ts = now
        self.last_reject_reason = ""
        self.last_source = "voice"
        self.on_command(cmd, lang)

    _YES_WORDS = frozenset({
        "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm",
        "affirmative", "go ahead", "do it", "proceed", "correct",
        "haan", "ha", "avunu", "houdu", "theek hai",
    })
    _NO_WORDS = frozenset({
        "no", "nope", "nah", "cancel", "stop", "deny", "abort",
        "don't", "dont", "forget it", "never mind", "nevermind",
        "nahi", "nahin", "vaddu", "ledu",
    })

    @classmethod
    def classify_yes_no(cls, text: str) -> str:
        t = re.sub(r"[^\w\s']", " ", text.lower()).strip()
        t = re.sub(r"\s+", " ", t)
        if not t:
            return "ambiguous"
        if t in cls._YES_WORDS:
            return "yes"
        if t in cls._NO_WORDS:
            return "no"
        words = t.split()
        if len(words) <= 3:
            if words[0] in cls._YES_WORDS:
                return "yes"
            if words[0] in cls._NO_WORDS:
                return "no"
        return "ambiguous"

    def set_pending_confirmation(
        self,
        step_id: str,
        prompt: str,
        timeout_s: float = 20.0,
        on_timeout: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.clear_pending_confirmation()
        self.pending_confirmation = {"step_id": step_id, "prompt": prompt}
        self.confirm_deadline = time.time() + timeout_s
        self.confirm_attempts = 0
        if on_timeout is not None:
            t = threading.Timer(timeout_s, self._on_confirm_timeout, args=(step_id, on_timeout))
            t.daemon = True
            t.start()
            self._confirm_timer = t

    def _on_confirm_timeout(self, step_id: str, on_timeout: Callable[[str], None]) -> None:
        pc = self.pending_confirmation
        if pc and pc.get("step_id") == step_id:
            self.clear_pending_confirmation()
            on_timeout(step_id)

    def clear_pending_confirmation(self) -> None:
        if self._confirm_timer is not None:
            self._confirm_timer.cancel()
            self._confirm_timer = None
        self.pending_confirmation = None
        self.confirm_deadline = 0.0
        self.confirm_attempts = 0

    def _handle_utterance(self, text: str) -> None:
        lang = detect_language(text)
        now = time.time()

        matched_wake, cleaned = self._strip_wake_word(text)
        if matched_wake:
            # Wake word interrupts any pending confirmation
            if self.pending_confirmation is not None and self.on_confirm_reply is not None:
                old_sid = str(self.pending_confirmation.get("step_id", ""))
                self.clear_pending_confirmation()
                if old_sid:
                    self.on_confirm_reply(old_sid, False, lang)
            if not cleaned:
                self.awaiting_command_until = now + 15.0
                self.on_wake(lang)
                return
            self.awaiting_command_until = 0.0
            self._dispatch_once(cleaned, lang)
            return

        # Confirmation turn bypasses wake word while awaiting_confirmation is active
        if self.pending_confirmation is not None and now <= self.confirm_deadline:
            sid = str(self.pending_confirmation.get("step_id", ""))
            decision = self.classify_yes_no(text)
            if decision == "yes":
                self.clear_pending_confirmation()
                if self.on_confirm_reply is not None and sid:
                    self.on_confirm_reply(sid, True, lang)
                return
            if decision == "no":
                self.clear_pending_confirmation()
                if self.on_confirm_reply is not None and sid:
                    self.on_confirm_reply(sid, False, lang)
                return
            self.confirm_attempts += 1
            if self.confirm_attempts >= 2:
                self.clear_pending_confirmation()
                if self.on_confirm_reply is not None and sid:
                    self.on_confirm_reply(sid, False, lang)
            elif self.on_confirm_reply is not None and sid:
                self.on_confirm_reply(f"REASK:{sid}", False, lang)
            return

        if now <= self.awaiting_command_until:
            self.awaiting_command_until = 0.0
            self._dispatch_once(text, lang)
            return

        # Direct short desktop commands also work without repeating wake word when Always-ON is active
        cleaned_cmd, reject_reason = self._classify_direct_command(text)
        if cleaned_cmd:
            self._dispatch_once(cleaned_cmd, lang)
        elif reject_reason:
            self.last_reject_reason = reject_reason

    @staticmethod
    def _extract_direct_command(text: str) -> Optional[str]:
        """Filter negations, hypotheticals, past-tense, and incomplete fragments; keep latest self-correction."""
        return ChinnuWakeListener._classify_direct_command(text)[0]

    @staticmethod
    def _classify_direct_command(text: str) -> tuple[Optional[str], str]:
        """Classify direct command with structured rejection reason; handles latest self-correction."""
        raw = text.strip()
        if not raw:
            return None, "empty"
        if raw.endswith("?"):
            return None, "question"
        low = re.sub(r"[^\w\s']", " ", raw.lower())
        low = re.sub(r"\s+", " ", low).strip()

        # Reject negations, hypotheticals, and past-tense statements
        if any(m in low for m in ("don't ", "do not ", "dont ", "never ")):
            return None, "negation"
        if any(m in low for m in ("should i ", "i want to ", "i might ", "might ", "later", "yesterday", "maybe ", "if i ", "would i ")):
            return None, "hypothetical"

        # Handle mid-utterance self-corrections ("open calculator, actually open notepad")
        for sep in (" actually ", " instead ", " sorry "):
            if sep in low:
                low = low.split(sep)[-1].strip()

        words = low.split()
        if len(words) < 2:
            return None, "incomplete_fragment"
        if len(words) > 8:
            return None, "mid_sentence_command"

        direct_verbs = (
            "open ", "close ", "search ", "play ", "launch ", "start ",
            "scroll ", "click ", "type ", "what is ", "explain ",
            "show ", "hide ", "label ",
        )
        if any(low.startswith(v) for v in direct_verbs):
            return low, ""
        return None, "mid_sentence_command"

    @staticmethod
    def classify_interruption(text: str) -> tuple[bool, Optional[str]]:
        """Detect explicit interruption/stop/cancel commands and optional replacement instruction."""
        raw = text.strip()
        if not raw:
            return False, None
        low = re.sub(r"[^\w\s']", " ", raw.lower())
        low = re.sub(r"\s+", " ", low).strip()
        m = re.match(
            r"^(?:hey\s+chinnu\s+|chinnu\s+)?(?:stop|cancel|abort|halt|never\s*mind)"
            r"(?:\s+(?:that|it|this|now|everything|all|the\s+current\s+task|current\s+task))*"
            r"(?:\s+(?:and|instead|then))*\s*(.*)$",
            low,
        )
        if not m:
            return False, None
        replacement = m.group(1).strip()
        return True, (replacement if replacement else None)

    def stop(self) -> None:
        self._running = False


class VoiceSubsystem:
    """Chinnu voice interaction subsystem: Wake-word, Multi-language STT, Windows SAPI TTS."""

    def __init__(self) -> None:
        self.config = VoiceConfig()
        self._tts_proc: Optional[subprocess.Popen[bytes]] = None
        self.is_listening = False
        self.is_speaking = False
        self.state: VoiceState = "idle"
        self.audio_level: float = 0.0
        self.last_response: str = ""
        self.speaker_verifier = SpeakerVerifier()
        self.wake_listener: Optional[ChinnuWakeListener] = None

    @staticmethod
    def is_loopback_url(url: str) -> bool:
        try:
            host = urlparse(url).hostname or ""
            if host in {"localhost", "127.0.0.1", "::1"}:
                return True
            return ipaddress.ip_address(host).is_loopback
        except Exception:
            return False

    def speak(self, text: str, lang: Optional[str] = None) -> dict[str, object]:
        self.interrupt_speech()
        if not text.strip():
            return {"ok": True, "message": "Nothing to speak"}
        self.last_response = text
        if sys.platform != "win32":
            return {"ok": False, "message": "Windows SAPI TTS requires win32"}
        self.state = "speaking"
        safe = text.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {max(-10, min(10, self.config.tts_rate))}; "
            f"$s.Volume = {max(0, min(100, self.config.tts_volume))}; "
            f"$s.Speak('{safe}')"
        )
        self._tts_proc = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps])
        self.is_speaking = True

        def _watch_tts() -> None:
            try:
                if self._tts_proc:
                    self._tts_proc.wait()
                time.sleep(0.30)  # 300ms post-speech echo guard
            finally:
                self.is_speaking = False
                if self.state == "speaking":
                    self.state = "listening" if (self.wake_listener and time.time() <= self.wake_listener.awaiting_command_until) else "idle"

        threading.Thread(target=_watch_tts, daemon=True).start()
        return {"ok": True, "message": "Speaking via Windows SAPI", "lang": lang or "en"}

    def interrupt_speech(self) -> None:
        if self._tts_proc and self._tts_proc.poll() is None:
            self._tts_proc.terminate()
        self._tts_proc = None
        self.is_speaking = False

    def start_wake_listener(self, on_command: Callable[[str, str], None]) -> bool:
        def _on_wake(lang: str) -> None:
            self.state = "listening"
            prompt = WAKE_RESPONSES.get(lang, WAKE_RESPONSES["en"])
            self.speak(prompt, lang=lang)

        def _on_cmd(cmd: str, lang: str) -> None:
            self.state = "thinking"
            on_command(cmd, lang)

        def _on_level(lvl: float) -> None:
            self.audio_level = round(lvl, 3)

        if self.wake_listener is None:
            self.wake_listener = ChinnuWakeListener(
                on_command=_on_cmd,
                on_wake=_on_wake,
                on_level=_on_level,
                language_getter=lambda: self.config.language,
                is_speaking_getter=lambda: self.is_speaking,
                speaker_verifier=self.speaker_verifier,
            )
        ok = self.wake_listener.start()
        self.is_listening = ok
        return ok

    def stop_wake_listener(self) -> None:
        if self.wake_listener:
            self.wake_listener.stop()
        self.is_listening = False
        self.state = "idle"
        self.audio_level = 0.0

    async def transcribe(self, audio_bytes: bytes, no_cloud: bool = False, api_key: Optional[str] = None) -> dict[str, object]:
        backend = self.config.stt_backend
        lang = None if self.config.language == "auto" else self.config.language.split("-")[0]
        if backend == "faster-whisper":
            try:
                import io
                from faster_whisper import WhisperModel
                if not hasattr(self, "_fw_model") or self._fw_model is None:
                    self._fw_model = WhisperModel("small", device="auto", compute_type="int8")
                segments, info = self._fw_model.transcribe(io.BytesIO(audio_bytes), language=lang)
                text = " ".join(s.text.strip() for s in segments).strip()
                return {"ok": True, "text": text, "language": getattr(info, "language", lang or "auto"), "backend": "faster-whisper", "cloud": False}
            except Exception as exc:
                return {"ok": False, "text": "", "error": f"faster-whisper error: {exc}", "cloud": False}

        if backend == "whisper-local":
            if not self.is_loopback_url(self.config.whisper_url):
                return {"ok": False, "text": "", "error": "Local Whisper URL must be loopback"}
            try:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    files = {"file": ("audio.wav", audio_bytes, "audio/wav")}
                    data = {"language": lang} if lang else {}
                    r = await client.post(self.config.whisper_url, files=files, data=data)
                    r.raise_for_status()
                    return {"ok": True, "text": r.json().get("text", ""), "backend": "whisper-local", "cloud": False}
            except Exception as exc:
                return {"ok": False, "text": "", "error": f"whisper-local unavailable: {exc}", "cloud": False}

        if no_cloud:
            return {"ok": False, "text": "", "error": "Cloud STT blocked in No-Cloud mode", "cloud": False}

        if backend == "openai" and api_key:
            async with httpx.AsyncClient(timeout=25.0) as client:
                files = {"file": ("audio.wav", audio_bytes, "audio/wav")}
                data = {"model": "gpt-4o-mini-transcribe"}
                if lang:
                    data["language"] = lang
                r = await client.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    files=files,
                    data=data,
                )
                r.raise_for_status()
                return {"ok": True, "text": r.json().get("text", ""), "backend": "openai", "cloud": True}

        return {"ok": False, "text": "", "error": f"STT backend '{backend}' not configured", "cloud": backend != "whisper-local"}

    def status(self) -> dict[str, object]:
        return {
            "assistant_name": self.config.assistant_name,
            "wake_word_enabled": self.config.wake_word_enabled,
            "language": self.config.language,
            "supported_languages": SUPPORTED_LANGUAGES,
            "stt_backend": self.config.stt_backend,
            "tts_backend": self.config.tts_backend,
            "is_listening": self.is_listening,
            "is_speaking": self.is_speaking,
            "state": self.state,
            "audio_level": self.audio_level,
            "last_heard": self.wake_listener.last_heard if self.wake_listener else "",
            "last_reject_reason": self.wake_listener.last_reject_reason if self.wake_listener else "",
            "last_source": self.wake_listener.last_source if self.wake_listener else "voice",
            "last_response": self.last_response,
            "speaker_enrolled": self.speaker_verifier.is_enrolled,
            "speaker_confidence": self.wake_listener.last_speaker_confidence if self.wake_listener else 1.0,
            "speaker_verified": self.wake_listener.last_speaker_verified if self.wake_listener else True,
            "noise_floor": round(self.wake_listener.noise_floor, 4) if self.wake_listener else 0.0,
            "wake_error": self.wake_listener.error if self.wake_listener else None,
            "live_mode_active": self.config.live_mode_active,
            "ts": time.time(),
        }
