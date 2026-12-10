"""Quota-free YouTube Live Chat listener (!clip commands + Chat Hype Velocity detector)."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

logger = logging.getLogger(__name__)

YT_ID_PATTERNS = [
    re.compile(r"(?:v=|youtu\.be/|youtube\.com/live/|youtube\.com/shorts/)([A-Za-z0-9_-]{11})"),
    re.compile(r"^([A-Za-z0-9_-]{11})$"),
]


def extract_youtube_video_id(url_or_id: str) -> str:
    """Extract an 11-character YouTube video ID from any YouTube URL or raw ID."""
    cleaned = url_or_id.strip()
    for pat in YT_ID_PATTERNS:
        m = pat.search(cleaned)
        if m:
            return m.group(1)
    raise ValueError(f"Could not extract a valid 11-character YouTube video ID from: {url_or_id}")


@dataclass
class ChatTriggerEvent:
    trigger_source: str  # "chat_clip" | "chat_spike"
    triggered_by: str
    note: str
    hype_velocity: float = 0.0


class ChatAnalyzer:
    """
    Pure, testable logic for parsing !clip commands, enforcing cooldowns,
    and detecting sudden chat hype spikes (Valorant aces/clutches).
    """

    def __init__(
        self,
        *,
        commands: list[str] | None = None,
        hype_keywords: list[str] | None = None,
        global_cooldown_sec: float = 30.0,
        user_cooldown_sec: float = 60.0,
        spike_enabled: bool = True,
        spike_min_messages: int = 8,
        spike_multiplier: float = 3.0,
        window_sec: float = 10.0,
    ) -> None:
        self.commands = [c.strip().lower() for c in (commands or ["!clip", "!clutch"]) if c.strip()]
        self.hype_keywords = [
            k.strip().lower()
            for k in (
                hype_keywords
                or ["ace", "clutch", "4k", "3k", "insane", "omg", "wtf", "sheesh", "goat", "w", "gg"]
            )
            if k.strip()
        ]
        self.global_cooldown_sec = global_cooldown_sec
        self.user_cooldown_sec = user_cooldown_sec
        self.spike_enabled = spike_enabled
        self.spike_min_messages = spike_min_messages
        self.spike_multiplier = spike_multiplier
        self.window_sec = window_sec

        self._last_global_trigger: float = -1e9
        self._user_last_trigger: dict[str, float] = {}
        self._recent_timestamps: deque[tuple[float, bool]] = deque()
        self._baseline_history: deque[float] = deque(maxlen=18)  # rolling 3-min baseline samples
        self._last_baseline_sample: float = 0.0

    def configure(
        self,
        *,
        commands: list[str],
        hype_keywords: list[str],
        global_cooldown_sec: float,
        user_cooldown_sec: float,
        spike_enabled: bool,
        spike_min_messages: int,
        spike_multiplier: float,
    ) -> None:
        self.commands = [c.strip().lower() for c in commands if c.strip()]
        self.hype_keywords = [k.strip().lower() for k in hype_keywords if k.strip()]
        self.global_cooldown_sec = global_cooldown_sec
        self.user_cooldown_sec = user_cooldown_sec
        self.spike_enabled = spike_enabled
        self.spike_min_messages = spike_min_messages
        self.spike_multiplier = spike_multiplier

    def _is_hype_message(self, text: str) -> bool:
        low = text.lower()
        if any(kw in low for kw in self.hype_keywords):
            return True
        if len(text) >= 4 and text.isupper() and any(ch.isalpha() for ch in text):
            return True
        return False

    def current_velocity(self, now: float | None = None) -> dict[str, float]:
        t = now if now is not None else time.monotonic()
        cutoff = t - self.window_sec
        while self._recent_timestamps and self._recent_timestamps[0][0] < cutoff:
            self._recent_timestamps.popleft()
        total = len(self._recent_timestamps)
        hype_count = sum(1 for _, is_hype in self._recent_timestamps if is_hype)
        baseline = (
            sum(self._baseline_history) / len(self._baseline_history)
            if self._baseline_history
            else max(1.0, total / 2.0)
        )
        return {
            "messages_per_10s": float(total),
            "hype_messages_per_10s": float(hype_count),
            "baseline_per_10s": round(baseline, 2),
        }

    def process_message(
        self,
        author: str,
        message: str,
        now: float | None = None,
    ) -> ChatTriggerEvent | None:
        """Process one incoming live chat message and return a trigger event if thresholds are met."""
        t = now if now is not None else time.monotonic()
        cleaned = message.strip()
        if not cleaned:
            return None

        is_hype = self._is_hype_message(cleaned)
        self._recent_timestamps.append((t, is_hype))

        # Prune old window entries
        cutoff = t - self.window_sec
        while self._recent_timestamps and self._recent_timestamps[0][0] < cutoff:
            self._recent_timestamps.popleft()

        # Sample baseline every 10 seconds (only when not currently spiking)
        if t - self._last_baseline_sample >= self.window_sec:
            self._last_baseline_sample = t
            self._baseline_history.append(float(len(self._recent_timestamps)))

        # 1. Explicit !clip / !clutch command detection
        parts = cleaned.split(maxsplit=1)
        first_token = parts[0].lower()
        if first_token in self.commands:
            note = parts[1].strip() if len(parts) > 1 else ""
            user_key = author.strip().lower() or "viewer"
            if t - self._user_last_trigger.get(user_key, -1e9) < self.user_cooldown_sec:
                return None
            if t - self._last_global_trigger < self.global_cooldown_sec:
                return None
            self._user_last_trigger[user_key] = t
            self._last_global_trigger = t
            return ChatTriggerEvent(
                trigger_source="chat_clip",
                triggered_by=author or "Chat Viewer",
                note=note or f"Triggered by {first_token}",
                hype_velocity=float(len(self._recent_timestamps)),
            )

        # 2. Automatic Chat Hype Velocity spike detection
        if self.spike_enabled and (t - self._last_global_trigger >= self.global_cooldown_sec):
            total_in_window = len(self._recent_timestamps)
            hype_in_window = sum(1 for _, h in self._recent_timestamps if h)
            baseline = (
                sum(self._baseline_history) / len(self._baseline_history)
                if self._baseline_history
                else 1.5
            )
            effective_baseline = max(1.5, baseline)
            if (
                total_in_window >= self.spike_min_messages
                and total_in_window >= effective_baseline * self.spike_multiplier
                and hype_in_window >= max(3, int(total_in_window * 0.35))
            ):
                self._last_global_trigger = t
                return ChatTriggerEvent(
                    trigger_source="chat_spike",
                    triggered_by="YouTube Chat Hype Spike",
                    note=f"Chat burst: {total_in_window} msgs / {int(self.window_sec)}s ({hype_in_window} hype)",
                    hype_velocity=float(total_in_window),
                )

        return None


class YouTubeChatListener:
    """Background thread listening to a live YouTube stream's chat via pytchat (0 API quota)."""

    def __init__(
        self,
        *,
        on_trigger: Callable[[ChatTriggerEvent], None],
        on_chat_message: Callable[[dict[str, Any]], None] | None = None,
        on_velocity: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_trigger = on_trigger
        self._on_chat_message = on_chat_message
        self._on_velocity = on_velocity
        self.analyzer = ChatAnalyzer()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._video_id: str = ""
        self._connected = False
        self._last_error: str | None = None
        self._total_messages = 0
        self._recent_messages: deque[dict[str, Any]] = deque(maxlen=60)

    def start(self, stream_url_or_id: str) -> dict[str, Any]:
        video_id = extract_youtube_video_id(stream_url_or_id)
        with self._lock:
            self.stop()
            self._video_id = video_id
            self._last_error = None
            self._stop_event.clear()
            self._connected = True
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(video_id,),
                daemon=True,
                name=f"yt-chat-{video_id}",
            )
            self._thread.start()
        return self.get_status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            self._connected = False
            t = self._thread
            self._thread = None
        if t and t.is_alive():
            t.join(timeout=2.0)
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        vel = self.analyzer.current_velocity()
        return {
            "connected": self._connected,
            "video_id": self._video_id,
            "total_messages": self._total_messages,
            "last_error": self._last_error,
            "velocity": vel,
            "recent_messages": list(self._recent_messages)[-25:],
        }

    def inject_simulated_message(self, author: str, message: str) -> ChatTriggerEvent | None:
        """Allow local testing/simulation of chat commands and hype spikes."""
        evt = self.analyzer.process_message(author, message)
        self._total_messages += 1
        chat_payload = {
            "platform": "youtube",
            "author": author,
            "message": message,
            "is_command": evt is not None and evt.trigger_source == "chat_clip",
            "is_spike": evt is not None and evt.trigger_source == "chat_spike",
            "timestamp": time.strftime("%H:%M:%S"),
        }
        self._recent_messages.append(chat_payload)
        if self._on_chat_message:
            self._on_chat_message(chat_payload)
        if evt is not None:
            self._on_trigger(evt)
        return evt

    def _run_loop(self, video_id: str) -> None:
        try:
            import pytchat  # type: ignore

            chat = pytchat.create(video_id=video_id, interruptable=False)
            last_vel_push = 0.0
            while not self._stop_event.is_set() and chat.is_alive():
                for c in chat.get().sync_items():
                    if self._stop_event.is_set():
                        break
                    author = getattr(c.author, "name", "Viewer")
                    msg = getattr(c, "message", "")
                    self._total_messages += 1
                    evt = self.analyzer.process_message(author, msg)
                    chat_payload = {
                        "platform": "youtube",
                        "author": author,
                        "message": msg,
                        "is_command": evt is not None and evt.trigger_source == "chat_clip",
                        "is_spike": evt is not None and evt.trigger_source == "chat_spike",
                        "timestamp": getattr(c, "datetime", time.strftime("%H:%M:%S")),
                    }
                    self._recent_messages.append(chat_payload)
                    if self._on_chat_message:
                        self._on_chat_message(chat_payload)
                    if evt is not None:
                        self._on_trigger(evt)

                now = time.monotonic()
                if now - last_vel_push >= 2.0 and self._on_velocity:
                    last_vel_push = now
                    self._on_velocity(self.analyzer.current_velocity(now))
                time.sleep(0.4)

            if not self._stop_event.is_set():
                self._last_error = "YouTube live chat ended or stream is offline."
        except Exception as exc:
            logger.warning("YouTube chat listener error for %s: %s", video_id, exc)
            self._last_error = str(exc)
        finally:
            self._connected = False
