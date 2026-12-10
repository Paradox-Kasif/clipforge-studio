"""Kick.com Live Chat listener via Kick Public Channel API + Pusher WebSocket.

Supports:
  - Channel URL or slug (`https://kick.com/username`, `kick.com/username`, `@username`, `username`)
  - Optional direct chatroom ID override (`chatroom:12345` or explicit chatroom_id)
  - Full !clip / !clutch commands, global & per-viewer cooldowns, and Chat Hype Velocity spikes
  - Auto-reconnect with Pusher keepalive heartbeat
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from collections import deque
from typing import Any, Callable

import httpx

from .youtube_chat import ChatAnalyzer, ChatTriggerEvent

logger = logging.getLogger(__name__)

KICK_PUSHER_WS_URL = (
    "wss://ws-us2.pusher.com/app/32cbd69e4b950bf97679"
    "?protocol=7&client=js&version=7.6.0&flash=false"
)

KICK_URL_PATTERNS = [
    re.compile(r"(?:https?://)?(?:www\.)?kick\.com/([A-Za-z0-9_-]{2,40})(?:/.*)?$", re.IGNORECASE),
    re.compile(r"^@?([A-Za-z0-9_-]{2,40})$"),
]

EMOTE_TAG_RE = re.compile(r"\[emote:\d+:([^\]]+)\]")


def extract_kick_channel_slug(url_or_slug: str) -> str:
    """Extract a Kick channel slug from a Kick URL, @handle, or raw username."""
    cleaned = url_or_slug.strip().split("?")[0].rstrip("/")
    if not cleaned:
        raise ValueError("Enter a Kick channel URL or username (e.g. kick.com/yourname).")
    if cleaned.lower().startswith("chatroom:"):
        return cleaned.lower()
    for pat in KICK_URL_PATTERNS:
        m = pat.match(cleaned)
        if m:
            slug = m.group(1).strip().lower()
            if slug in {"video", "videos", "categories", "browse", "api"}:
                raise ValueError(f"'{url_or_slug}' is not a Kick channel URL. Paste https://kick.com/<channel>.")
            return slug
    raise ValueError(f"Could not extract a valid Kick channel name from: {url_or_slug}")


def clean_kick_message_text(text: str) -> str:
    """Convert Kick emote tags like [emote:123:KEKW] into readable text for commands & hype scoring."""
    return EMOTE_TAG_RE.sub(r"\1", text or "").strip()


def fetch_kick_channel_info(slug: str, timeout: float = 10.0) -> dict[str, Any]:
    """Fetch public Kick channel metadata and chatroom ID via Kick's public channel API."""
    clean_slug = slug.strip().lower()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Referer": f"https://kick.com/{clean_slug}",
    }
    last_status = 0
    last_err = ""
    for api_ver in ("v2", "v1"):
        url = f"https://kick.com/api/{api_ver}/channels/{clean_slug}"
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                resp = client.get(url, headers=headers)
            last_status = resp.status_code
            if resp.status_code == 404:
                raise ValueError(f"Kick channel '{clean_slug}' was not found.")
            if resp.status_code == 200:
                data = resp.json()
                chatroom = data.get("chatroom") or {}
                chatroom_id = chatroom.get("id")
                if not chatroom_id:
                    raise ValueError(f"Kick channel '{clean_slug}' has no active chatroom ID.")
                livestream = data.get("livestream") or {}
                return {
                    "slug": data.get("slug") or clean_slug,
                    "channel_id": data.get("id"),
                    "chatroom_id": int(chatroom_id),
                    "is_live": bool(livestream),
                    "stream_title": str(livestream.get("session_title") or ""),
                }
            last_err = f"HTTP {resp.status_code}"
        except ValueError:
            raise
        except Exception as exc:
            last_err = str(exc)

    raise RuntimeError(
        f"Could not reach Kick API for '{clean_slug}' ({last_err or f'HTTP {last_status}'}). "
        "You can also enter your Kick Chatroom ID directly in Settings."
    )


def parse_kick_pusher_chat_event(raw_frame: str) -> tuple[str, str] | None:
    """Parse a Kick Pusher WebSocket JSON frame into (username, clean_message) or None."""
    try:
        packet = json.loads(raw_frame)
    except (json.JSONDecodeError, TypeError):
        return None

    event_name = str(packet.get("event") or "")
    if event_name not in {
        "App\\Events\\ChatMessageEvent",
        "App\\Events\\ChatMessageSentEvent",
    }:
        return None

    raw_data = packet.get("data")
    if not raw_data:
        return None
    if isinstance(raw_data, str):
        try:
            data = json.loads(raw_data)
        except json.JSONDecodeError:
            return None
    elif isinstance(raw_data, dict):
        data = raw_data
    else:
        return None

    # v2 schema: {"content": "...", "sender": {"username": "..."}}
    # v1 schema: {"message": "...", "user": {"username": "..."}}
    sender = data.get("sender") or data.get("user") or {}
    username = str(sender.get("username") or sender.get("slug") or "KickViewer").strip()
    content = data.get("content")
    if content is None:
        content = data.get("message")
    cleaned = clean_kick_message_text(str(content or ""))
    if not cleaned:
        return None
    return username, cleaned


class KickChatListener:
    """Background WebSocket listener for Kick live chat (!clip commands + Hype Velocity)."""

    def __init__(
        self,
        *,
        on_trigger: Callable[[ChatTriggerEvent], None],
        on_chat_message: Callable[[dict[str, Any]], None] | None = None,
        on_velocity: Callable[[dict[str, Any]], None] | None = None,
        on_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_trigger = on_trigger
        self._on_chat_message = on_chat_message
        self._on_velocity = on_velocity
        self._on_status = on_status
        self.analyzer = ChatAnalyzer()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._channel_slug: str = ""
        self._chatroom_id: int | None = None
        self._is_live: bool = False
        self._stream_title: str = ""
        self._connected: bool = False
        self._last_error: str | None = None
        self._total_messages: int = 0
        self._recent_messages: deque[dict[str, Any]] = deque(maxlen=60)

    def start(self, channel_or_url: str, chatroom_id: int | None = None) -> dict[str, Any]:
        slug = extract_kick_channel_slug(channel_or_url)
        resolved_chatroom_id = chatroom_id
        is_live = False
        stream_title = ""

        if slug.startswith("chatroom:"):
            cid_str = slug.split(":", 1)[1].strip()
            if not cid_str.isdigit():
                raise ValueError("Invalid Kick chatroom format. Use chatroom:<numeric_id>.")
            resolved_chatroom_id = int(cid_str)
            slug = f"chatroom-{resolved_chatroom_id}"
        elif resolved_chatroom_id is None:
            info = fetch_kick_channel_info(slug)
            slug = info["slug"]
            resolved_chatroom_id = int(info["chatroom_id"])
            is_live = bool(info.get("is_live"))
            stream_title = str(info.get("stream_title") or "")

        assert resolved_chatroom_id is not None

        with self._lock:
            self.stop()
            self._channel_slug = slug
            self._chatroom_id = resolved_chatroom_id
            self._is_live = is_live
            self._stream_title = stream_title
            self._last_error = None
            self._stop_event.clear()
            self._connected = True
            self._thread = threading.Thread(
                target=self._thread_entry,
                args=(slug, resolved_chatroom_id),
                daemon=True,
                name=f"kick-chat-{slug}",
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
            t.join(timeout=2.5)
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        vel = self.analyzer.current_velocity()
        return {
            "connected": self._connected,
            "platform": "kick",
            "channel_slug": self._channel_slug,
            "chatroom_id": self._chatroom_id,
            "is_live": self._is_live,
            "stream_title": self._stream_title,
            "total_messages": self._total_messages,
            "last_error": self._last_error,
            "velocity": vel,
            "recent_messages": list(self._recent_messages)[-25:],
        }

    def _emit_status(self) -> None:
        if self._on_status:
            try:
                self._on_status(self.get_status())
            except Exception:
                pass

    def _process_incoming(self, author: str, message: str) -> ChatTriggerEvent | None:
        evt = self.analyzer.process_message(author, message)
        if evt is not None:
            if evt.trigger_source == "chat_spike":
                evt = ChatTriggerEvent(
                    trigger_source="chat_spike",
                    triggered_by="Kick Chat Hype Spike",
                    note=evt.note,
                    hype_velocity=evt.hype_velocity,
                )
            else:
                evt = ChatTriggerEvent(
                    trigger_source="chat_clip",
                    triggered_by=f"{author} (Kick)" if author else "Kick Viewer",
                    note=evt.note,
                    hype_velocity=evt.hype_velocity,
                )
        self._total_messages += 1
        chat_payload = {
            "platform": "kick",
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

    def inject_simulated_message(self, author: str, message: str) -> ChatTriggerEvent | None:
        """Allow offline testing/simulation of Kick chat !clip commands & hype spikes."""
        return self._process_incoming(author, clean_kick_message_text(message))

    def _thread_entry(self, slug: str, chatroom_id: int) -> None:
        try:
            asyncio.run(self._ws_loop(slug, chatroom_id))
        except Exception as exc:
            logger.warning("Kick chat listener exited for %s: %s", slug, exc)
            if not self._stop_event.is_set():
                self._last_error = str(exc)
        finally:
            self._connected = False
            self._emit_status()

    async def _ws_loop(self, slug: str, chatroom_id: int) -> None:
        import websockets

        channel_name = f"chatrooms.{chatroom_id}.v2"
        last_vel_push = 0.0
        reconnect_delay = 2.0

        while not self._stop_event.is_set():
            try:
                async with websockets.connect(
                    KICK_PUSHER_WS_URL,
                    ping_interval=25,
                    ping_timeout=20,
                    close_timeout=5,
                    max_size=2 * 1024 * 1024,
                ) as ws:
                    reconnect_delay = 2.0
                    self._last_error = None
                    self._connected = True
                    sub_payload = {
                        "event": "pusher:subscribe",
                        "data": {"auth": "", "channel": channel_name},
                    }
                    await ws.send(json.dumps(sub_payload))
                    self._emit_status()
                    logger.info("Connected to Kick chat '%s' (%s)", slug, channel_name)

                    while not self._stop_event.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.5)
                        except asyncio.TimeoutError:
                            now = time.monotonic()
                            if now - last_vel_push >= 2.0 and self._on_velocity:
                                last_vel_push = now
                                self._on_velocity(self.analyzer.current_velocity(now))
                            continue

                        if isinstance(raw, bytes):
                            raw = raw.decode("utf-8", errors="ignore")

                        # Handle Pusher ping/pong keepalive
                        if '"pusher:ping"' in raw:
                            await ws.send(json.dumps({"event": "pusher:pong", "data": {}}))
                            continue

                        parsed = parse_kick_pusher_chat_event(raw)
                        if parsed is not None:
                            author, text = parsed
                            self._process_incoming(author, text)

                        now = time.monotonic()
                        if now - last_vel_push >= 2.0 and self._on_velocity:
                            last_vel_push = now
                            self._on_velocity(self.analyzer.current_velocity(now))

            except Exception as exc:
                if self._stop_event.is_set():
                    break
                logger.warning("Kick WebSocket dropped for %s (%s); reconnecting in %.0fs", slug, exc, reconnect_delay)
                self._last_error = f"Reconnecting to Kick chat... ({exc})"
                self._emit_status()
                for _ in range(int(reconnect_delay * 4)):
                    if self._stop_event.is_set():
                        break
                    await asyncio.sleep(0.25)
                reconnect_delay = min(15.0, reconnect_delay * 1.5)
