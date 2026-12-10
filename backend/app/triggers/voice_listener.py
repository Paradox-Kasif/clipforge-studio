"""Local, Vanguard-safe voice command clip trigger ('Clip that', 'Clip it', etc.).

Uses sounddevice for background Windows microphone capture (works even when Valorant is
fullscreen and the browser tab is closed), energy-based VAD gating for <0.5% idle CPU,
and faster-whisper 'tiny.en' (int8 CPU, 2 threads) to transcribe short utterances locally.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections import deque
from datetime import datetime
from math import gcd
from typing import Any, Callable

import numpy as np
from scipy.signal import resample_poly

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000

DEFAULT_VOICE_PHRASES = [
    "clip that",
    "clip it",
    "clip this",
    "save that clip",
    "clipforge",
]

# Common short-utterance transcription variants normalized before phrase matching
_PHRASE_NORMALIZATIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bclipped\s+that\b"), "clip that"),
    (re.compile(r"\bclip\s+dat\b"), "clip that"),
    (re.compile(r"\bclipt\s+that\b"), "clip that"),
    (re.compile(r"\bclipped\s+it\b"), "clip it"),
    (re.compile(r"\bclipped\s+this\b"), "clip this"),
    (re.compile(r"\bclip\s+forge\b"), "clipforge"),
]

_VOICE_MODEL_LOCK = threading.Lock()
_VOICE_MODEL_CACHE: Any = None


def normalize_voice_text(text: str) -> str:
    """Lowercase, strip punctuation, collapse spaces, and normalize common Whisper variants."""
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    for pat, repl in _PHRASE_NORMALIZATIONS:
        cleaned = pat.sub(repl, cleaned)
    return cleaned


def parse_voice_phrases(phrases_csv: str) -> list[str]:
    """Parse comma-separated wake phrases into normalized non-empty strings."""
    items: list[str] = []
    for raw in (phrases_csv or "").split(","):
        norm = normalize_voice_text(raw)
        if norm and norm not in items:
            items.append(norm)
    return items or list(DEFAULT_VOICE_PHRASES)


def match_voice_phrase(transcript: str, phrases: list[str]) -> str | None:
    """Return the first configured wake phrase matched on word boundaries, or None."""
    norm_text = normalize_voice_text(transcript)
    if not norm_text:
        return None
    for phrase in phrases:
        norm_phrase = normalize_voice_text(phrase)
        if not norm_phrase:
            continue
        if re.search(rf"(?<!\w){re.escape(norm_phrase)}(?!\w)", norm_text):
            return phrase
    return None


def list_input_microphones() -> list[dict[str, Any]]:
    """Return deduplicated list of available local input microphone devices."""
    try:
        import sounddevice as sd  # type: ignore
    except Exception:
        return []

    try:
        raw_devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        default_in = sd.default.device[0] if sd.default.device is not None else -1
    except Exception as exc:
        logger.debug("Could not query audio devices: %s", exc)
        return []

    seen_names: set[str] = set()
    mics: list[dict[str, Any]] = []

    # Prefer WASAPI / DirectSound / MME clean device names
    for idx, dev in enumerate(raw_devices):
        max_in = int(dev.get("max_input_channels", 0) or 0)
        if max_in <= 0:
            continue
        name = str(dev.get("name", "")).strip()
        if not name:
            continue
        low = name.lower()
        if low in {"microsoft sound mapper - input", "primary sound capture driver"}:
            continue
        if low in seen_names:
            continue
        seen_names.add(low)
        host_idx = int(dev.get("hostapi", 0) or 0)
        host_name = (
            str(hostapis[host_idx].get("name", "")) if 0 <= host_idx < len(hostapis) else ""
        )
        mics.append(
            {
                "index": idx,
                "name": name,
                "hostapi": host_name,
                "default_samplerate": int(dev.get("default_samplerate", 48000) or 48000),
                "is_default": idx == default_in,
            }
        )
    return mics


def _resolve_device_index(device_name: str) -> tuple[int | None, str]:
    """Resolve a saved microphone name into a current sounddevice index (or None for system default)."""
    clean = (device_name or "").strip()
    if not clean:
        return None, "Default System Microphone"
    try:
        import sounddevice as sd  # type: ignore

        raw_devices = sd.query_devices()
        low_target = clean.lower()
        # Exact match first
        for idx, dev in enumerate(raw_devices):
            if int(dev.get("max_input_channels", 0) or 0) <= 0:
                continue
            name = str(dev.get("name", "")).strip()
            if name.lower() == low_target:
                return idx, name
        # Substring fallback
        for idx, dev in enumerate(raw_devices):
            if int(dev.get("max_input_channels", 0) or 0) <= 0:
                continue
            name = str(dev.get("name", "")).strip()
            if low_target in name.lower():
                return idx, name
    except Exception:
        pass
    return None, "Default System Microphone"


def _resample_to_16k(audio: np.ndarray, src_rate: int) -> np.ndarray:
    if src_rate == TARGET_SAMPLE_RATE or audio.size == 0:
        return audio.astype(np.float32, copy=False)
    g = gcd(int(src_rate), TARGET_SAMPLE_RATE)
    up = TARGET_SAMPLE_RATE // g
    down = int(src_rate) // g
    return resample_poly(audio, up, down).astype(np.float32)


def _get_voice_whisper_model():
    """Load & cache the tiny.en int8 CPU Whisper model for fast wake-phrase detection."""
    global _VOICE_MODEL_CACHE
    with _VOICE_MODEL_LOCK:
        if _VOICE_MODEL_CACHE is None:
            from faster_whisper import WhisperModel  # type: ignore

            _VOICE_MODEL_CACHE = WhisperModel(
                "tiny.en",
                device="cpu",
                compute_type="int8",
                cpu_threads=2,
            )
        return _VOICE_MODEL_CACHE


class VoiceClipService:
    """Background voice command listener ('Clip that') with energy-gated local Whisper."""

    def __init__(
        self,
        *,
        on_trigger: Callable[[str, str], None],
        on_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._on_trigger = on_trigger
        self._on_status = on_status
        self._lock = threading.RLock()

        self._enabled: bool = False
        self._listening: bool = False
        self._model_ready: bool = False
        self._model_loading: bool = False
        self._device_pref: str = ""
        self._device_name: str = "Default System Microphone"
        self._phrases: list[str] = list(DEFAULT_VOICE_PHRASES)
        self._sensitivity: float = 0.018
        self._cooldown_sec: float = 20.0
        self._last_trigger_mono: float = -1e9

        self._last_heard: str = ""
        self._last_heard_at: str = ""
        self._last_triggered_phrase: str = ""
        self._last_triggered_at: str = ""
        self._trigger_count: int = 0
        self._last_error: str | None = None

        self._stop_event = threading.Event()
        self._stream: Any = None
        self._worker_thread: threading.Thread | None = None
        self._utterance_queue: queue.Queue[tuple[np.ndarray, int]] = queue.Queue(maxsize=3)

        # Energy-VAD framing state (touched only from audio callback)
        self._capture_rate: int = TARGET_SAMPLE_RATE
        self._pre_roll: deque[np.ndarray] = deque(maxlen=9)  # ~450ms at 50ms/block
        self._speech_chunks: list[np.ndarray] = []
        self._in_speech: bool = False
        self._silence_blocks: int = 0
        self._speech_blocks: int = 0

    def configure(
        self,
        *,
        enabled: bool,
        phrases: list[str],
        device_name: str = "",
        sensitivity: float = 0.018,
        cooldown_sec: float = 20.0,
    ) -> dict[str, Any]:
        with self._lock:
            clean_phrases = [normalize_voice_text(p) for p in phrases if normalize_voice_text(p)]
            self._phrases = clean_phrases or list(DEFAULT_VOICE_PHRASES)
            self._sensitivity = max(0.004, min(0.12, float(sensitivity)))
            self._cooldown_sec = max(5.0, float(cooldown_sec))
            device_changed = (device_name or "").strip() != self._device_pref
            self._device_pref = (device_name or "").strip()

            if enabled:
                if not self._enabled or not self._listening or device_changed:
                    self._start_locked()
            else:
                self._stop_locked()
        self._emit_status()
        return self.get_status()

    def start(self) -> dict[str, Any]:
        with self._lock:
            self._start_locked()
        self._emit_status()
        return self.get_status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_locked()
        self._emit_status()
        return self.get_status()

    def _start_locked(self) -> None:
        self._stop_locked()
        self._enabled = True
        self._last_error = None
        self._stop_event.clear()

        try:
            import sounddevice as sd  # type: ignore
        except ImportError:
            self._last_error = "sounddevice package is not installed."
            self._listening = False
            return

        dev_idx, resolved_name = _resolve_device_index(self._device_pref)
        self._device_name = resolved_name

        # Reset VAD state
        self._pre_roll.clear()
        self._speech_chunks.clear()
        self._in_speech = False
        self._silence_blocks = 0
        self._speech_blocks = 0
        while not self._utterance_queue.empty():
            try:
                self._utterance_queue.get_nowait()
            except queue.Empty:
                break

        # Open microphone stream: try 16kHz first, fall back to device native sample rate
        rates_to_try: list[int] = [TARGET_SAMPLE_RATE]
        try:
            dev_info = sd.query_devices(dev_idx if dev_idx is not None else sd.default.device[0], "input")
            native_sr = int(dev_info.get("default_samplerate", 48000) or 48000)
            if native_sr not in rates_to_try:
                rates_to_try.append(native_sr)
            if not self._device_pref and dev_info.get("name"):
                self._device_name = str(dev_info["name"]).strip()
        except Exception:
            rates_to_try.extend([48000, 44100])

        stream = None
        last_open_err: Exception | None = None
        for sr in rates_to_try:
            try:
                blocksize = max(256, int(round(sr * 0.05)))  # 50ms block
                self._capture_rate = sr
                stream = sd.InputStream(
                    device=dev_idx,
                    samplerate=sr,
                    channels=1,
                    dtype="float32",
                    blocksize=blocksize,
                    callback=self._audio_callback,
                )
                stream.start()
                break
            except Exception as exc:
                last_open_err = exc
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                    stream = None

        if stream is None:
            self._listening = False
            self._last_error = f"Could not open microphone ({self._device_name}): {last_open_err}"
            logger.warning("VoiceClipService mic open failed: %s", self._last_error)
            return

        self._stream = stream
        self._listening = True
        self._worker_thread = threading.Thread(
            target=self._transcribe_loop,
            daemon=True,
            name="clipforge-voice-trigger",
        )
        self._worker_thread.start()
        logger.info(
            "Voice clipping started on '%s' @ %d Hz (phrases=%s)",
            self._device_name,
            self._capture_rate,
            self._phrases,
        )

    def _stop_locked(self) -> None:
        self._enabled = False
        self._listening = False
        self._model_loading = False
        self._stop_event.set()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=1.5)
        self._worker_thread = None

    def _enqueue_utterance(self, chunks: list[np.ndarray]) -> None:
        if not chunks:
            return
        audio = np.concatenate(chunks)
        if self._utterance_queue.full():
            try:
                self._utterance_queue.get_nowait()
            except queue.Empty:
                pass
        try:
            self._utterance_queue.put_nowait((audio, self._capture_rate))
        except queue.Full:
            pass

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        if self._stop_event.is_set() or frames <= 0:
            return
        block = indata[:, 0].copy()
        rms = float(np.sqrt(np.mean(block * block) + 1e-12))

        if rms >= self._sensitivity:
            if not self._in_speech:
                self._in_speech = True
                self._speech_chunks = list(self._pre_roll)
                self._speech_blocks = 0
            self._speech_chunks.append(block)
            self._speech_blocks += 1
            self._silence_blocks = 0

            # Flush rolling window every ~2.8s during continuous speech so mid-sentence "clip that" still fires
            if self._speech_blocks >= 56:
                self._enqueue_utterance(self._speech_chunks)
                # Keep trailing ~0.6s overlap so phrase split across boundary is not lost
                self._speech_chunks = self._speech_chunks[-12:]
                self._speech_blocks = 12
        else:
            if self._in_speech:
                self._speech_chunks.append(block)
                self._silence_blocks += 1
                # ~0.55s trailing silence ends utterance
                if self._silence_blocks >= 11:
                    if self._speech_blocks >= 5:  # >= 250ms speech
                        self._enqueue_utterance(self._speech_chunks)
                    self._in_speech = False
                    self._speech_chunks = []
                    self._speech_blocks = 0
                    self._silence_blocks = 0
            self._pre_roll.append(block)

    def _transcribe_loop(self) -> None:
        # Warm up tiny.en model once in background so first "Clip that" has near-zero delay
        with self._lock:
            self._model_loading = True
        self._emit_status()

        try:
            model = _get_voice_whisper_model()
            with self._lock:
                self._model_ready = True
                self._model_loading = False
                self._last_error = None
            self._emit_status()
        except Exception as exc:
            with self._lock:
                self._model_loading = False
                self._listening = False
                self._last_error = f"Voice model load failed: {exc}"
            logger.error("VoiceClipService Whisper init failed: %s", exc)
            self._emit_status()
            return

        while not self._stop_event.is_set():
            try:
                raw_audio, src_rate = self._utterance_queue.get(timeout=0.35)
            except queue.Empty:
                continue

            if self._stop_event.is_set():
                break

            try:
                audio_16k = _resample_to_16k(raw_audio, src_rate)
                if audio_16k.size < 4000:  # < 0.25s
                    continue
                with self._lock:
                    phrases_snapshot = list(self._phrases)
                prompt = "Gaming voice commands: " + ", ".join(phrases_snapshot)
                segments, _info = model.transcribe(
                    audio_16k,
                    language="en",
                    beam_size=1,
                    best_of=1,
                    vad_filter=False,
                    condition_on_previous_text=False,
                    initial_prompt=prompt,
                )
                heard = " ".join((s.text or "").strip() for s in segments).strip()
                if heard:
                    self._process_transcript(heard, now_mono=time.monotonic())
            except Exception as exc:
                logger.debug("Voice utterance transcribe error: %s", exc)

    def _process_transcript(self, text: str, *, now_mono: float) -> dict[str, Any]:
        ts = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            self._last_heard = text[:120]
            self._last_heard_at = ts
            phrases = list(self._phrases)
            cooldown = self._cooldown_sec
            last_trig = self._last_trigger_mono

        matched = match_voice_phrase(text, phrases)
        triggered = False
        cooldown_blocked = False

        if matched:
            if (now_mono - last_trig) >= cooldown:
                with self._lock:
                    self._last_trigger_mono = now_mono
                    self._last_triggered_phrase = matched
                    self._last_triggered_at = ts
                    self._trigger_count += 1
                triggered = True
                logger.info("Voice clip command matched '%s' in: %s", matched, text)
                try:
                    self._on_trigger(matched, text)
                except Exception as exc:
                    logger.error("Voice trigger callback error: %s", exc)
            else:
                cooldown_blocked = True

        self._emit_status()
        return {
            "heard": text,
            "matched_phrase": matched,
            "triggered": triggered,
            "cooldown_blocked": cooldown_blocked,
        }

    def simulate_phrase(self, text: str, *, now_mono: float | None = None) -> dict[str, Any]:
        """Inject a spoken phrase directly into the matcher (for offline testing)."""
        return self._process_transcript(
            text.strip(),
            now_mono=now_mono if now_mono is not None else time.monotonic(),
        )

    def _emit_status(self) -> None:
        if self._on_status:
            try:
                self._on_status(self.get_status())
            except Exception:
                pass

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._enabled,
                "listening": self._listening,
                "model_ready": self._model_ready,
                "model_loading": self._model_loading,
                "device_name": self._device_name,
                "phrases": list(self._phrases),
                "sensitivity": self._sensitivity,
                "cooldown_sec": int(self._cooldown_sec),
                "last_heard": self._last_heard,
                "last_heard_at": self._last_heard_at,
                "last_triggered_phrase": self._last_triggered_phrase,
                "last_triggered_at": self._last_triggered_at,
                "trigger_count": self._trigger_count,
                "last_error": self._last_error,
            }
