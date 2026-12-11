"""Unified trigger coordinator connecting OBS, YouTube Chat, Hotkeys, and the render queue."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..config import RAW_CLIPS_DIR
from ..db import Database
from ..models import ClipRecord
from ..pipeline.renderer import generate_synthetic_valorant_clip, probe_media
from ..ws_manager import EventHub
from .hotkey_listener import HotkeyService
from .kick_chat import KickChatListener
from .obs_client import OBSController
from .voice_listener import VoiceClipService, parse_voice_phrases
from .youtube_chat import ChatTriggerEvent, YouTubeChatListener

logger = logging.getLogger(__name__)


class TriggerCoordinator:
    """Orchestrates live triggers into saved raw clips and pipeline jobs."""

    def __init__(
        self,
        *,
        db: Database,
        hub: EventHub,
        enqueue_clip: Callable[[int], None],
    ) -> None:
        self.db = db
        self.hub = hub
        self._enqueue_clip = enqueue_clip
        self._capture_lock = threading.Lock()
        self._last_raw_replay: dict[str, Any] | None = None

        self.obs = OBSController()
        self.chat = YouTubeChatListener(
            on_trigger=self._handle_chat_trigger,
            on_chat_message=lambda msg: self.hub.publish_sync("chat_message", msg),
            on_velocity=lambda vel: self.hub.publish_sync("chat_velocity", {**vel, "platform": "youtube"}),
        )
        self.kick_chat = KickChatListener(
            on_trigger=self._handle_chat_trigger,
            on_chat_message=lambda msg: self.hub.publish_sync("chat_message", msg),
            on_velocity=lambda vel: self.hub.publish_sync("chat_velocity", {**vel, "platform": "kick"}),
            on_status=lambda st: self.hub.publish_sync("kick_chat_status", st),
        )
        self.hotkey = HotkeyService(
            on_trigger=self._handle_hotkey_trigger,
            on_raw_replay=self._handle_raw_replay_hotkey_trigger,
        )
        self.voice = VoiceClipService(
            on_trigger=self._handle_voice_trigger,
            on_status=lambda st: self.hub.publish_sync("voice_status", st),
        )
        self.sync_settings_from_db()

    def sync_settings_from_db(self) -> None:
        settings = self.db.get_effective_settings()
        chat_cfg = dict(
            commands=[c.strip() for c in settings.clip_commands.split(",") if c.strip()],
            hype_keywords=[k.strip() for k in settings.chat_hype_keywords.split(",") if k.strip()],
            global_cooldown_sec=float(settings.clip_global_cooldown_sec),
            user_cooldown_sec=float(settings.clip_user_cooldown_sec),
            spike_enabled=settings.chat_spike_enabled,
            spike_min_messages=settings.chat_spike_min_messages,
            spike_multiplier=settings.chat_spike_multiplier,
        )
        self.chat.analyzer.configure(**chat_cfg)
        self.kick_chat.analyzer.configure(**chat_cfg)
        self.hotkey.configure(
            auto_clip_enabled=settings.hotkey_enabled,
            auto_clip_combo=settings.hotkey_combo,
            raw_replay_enabled=settings.raw_replay_hotkey_enabled,
            raw_replay_combo=settings.raw_replay_hotkey_combo,
        )
        self.voice.configure(
            enabled=settings.voice_clip_enabled,
            phrases=parse_voice_phrases(settings.voice_clip_phrases),
            device_name=settings.voice_clip_device,
            sensitivity=settings.voice_clip_sensitivity,
            cooldown_sec=float(settings.voice_clip_cooldown_sec),
        )

    def shutdown(self) -> None:
        self.voice.stop()
        self.hotkey.stop()
        self.kick_chat.stop()
        self.chat.stop()
        self.obs.disconnect()

    def _handle_voice_trigger(self, phrase: str, full_text: str) -> None:
        self.hub.publish_sync(
            "trigger_fired",
            {
                "trigger_source": "voice_clip",
                "triggered_by": "Voice Command",
                "note": f'Voice: "{phrase}"',
            },
        )
        threading.Thread(
            target=self._safe_trigger_live_capture,
            kwargs={
                "trigger_source": "voice_clip",
                "triggered_by": f'Voice ("{phrase}")',
                "note": full_text[:120] or f'Voice: "{phrase}"',
            },
            daemon=True,
        ).start()

    def _handle_hotkey_trigger(self) -> None:
        threading.Thread(
            target=self._safe_trigger_live_capture,
            kwargs={
                "trigger_source": "hotkey",
                "triggered_by": "Streamer Hotkey",
                "note": "In-game hotkey clip",
            },
            daemon=True,
        ).start()

    def _handle_raw_replay_hotkey_trigger(self) -> None:
        threading.Thread(
            target=self._safe_trigger_raw_replay_save,
            kwargs={"triggered_by": "Raw Replay Hotkey"},
            daemon=True,
        ).start()

    def _safe_trigger_raw_replay_save(self, *, triggered_by: str) -> dict[str, Any] | None:
        try:
            return self.trigger_raw_replay_save(triggered_by=triggered_by)
        except Exception as exc:
            logger.error("Raw replay save failed: %s", exc)
            self.hub.publish_sync(
                "trigger_error",
                {
                    "trigger_source": "raw_replay_hotkey",
                    "error": str(exc),
                },
            )
            return None

    def trigger_raw_replay_save(self, *, triggered_by: str = "Raw Replay Hotkey") -> dict[str, Any]:
        """Save the full OBS Replay Buffer purely as a raw file (completely bypasses automated clipping)."""
        with self._capture_lock:
            settings = self.db.get_effective_settings()
            saved_path = self.obs.save_replay_buffer_raw(
                fallback_replay_dir=settings.obs_replay_dir,
            )
            size_mb = round(saved_path.stat().st_size / (1024.0 * 1024.0), 2) if saved_path.exists() else 0.0
            try:
                info = probe_media(saved_path)
                dur = round(info.duration_sec, 1)
            except Exception:
                dur = 0.0
            payload = {
                "filename": saved_path.name,
                "path": str(saved_path),
                "size_mb": size_mb,
                "duration_sec": dur,
                "triggered_by": triggered_by,
                "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            self._last_raw_replay = payload
            self.hub.publish_sync("raw_replay_saved", payload)
            return payload

    def _handle_chat_trigger(self, evt: ChatTriggerEvent) -> None:
        self.hub.publish_sync(
            "trigger_fired",
            {
                "trigger_source": evt.trigger_source,
                "triggered_by": evt.triggered_by,
                "note": evt.note,
            },
        )
        threading.Thread(
            target=self._safe_trigger_live_capture,
            kwargs={
                "trigger_source": evt.trigger_source,
                "triggered_by": evt.triggered_by,
                "note": evt.note,
            },
            daemon=True,
        ).start()

    def _safe_trigger_live_capture(
        self,
        *,
        trigger_source: str,
        triggered_by: str,
        note: str,
    ) -> ClipRecord | None:
        try:
            return self.trigger_live_capture(
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                note=note,
            )
        except Exception as exc:
            logger.error("Live capture failed (%s): %s", trigger_source, exc)
            self.hub.publish_sync(
                "trigger_error",
                {
                    "trigger_source": trigger_source,
                    "error": str(exc),
                },
            )
            return None

    def trigger_live_capture(
        self,
        *,
        trigger_source: str = "manual",
        triggered_by: str = "Streamer",
        note: str = "",
    ) -> ClipRecord:
        """Ask OBS to save its Replay Buffer, apply the capture-seconds window, and enqueue the clip."""
        with self._capture_lock:
            settings = self.db.get_effective_settings()
            raw_path = self.obs.save_replay_and_wait(
                fallback_replay_dir=settings.obs_replay_dir,
            )
            info = probe_media(raw_path)
            capture_sec = max(5.0, float(settings.default_clip_duration_sec))
            if info.duration_sec > capture_sec + 0.5:
                win_start = round(max(0.0, info.duration_sec - capture_sec), 2)
                win_end = round(info.duration_sec, 2)
            else:
                win_start = 0.0
                win_end = round(info.duration_sec, 2)
            return self.ingest_raw_file(
                raw_path=raw_path,
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                note=note,
                start_sec=win_start,
                end_sec=win_end,
            )

    def trigger_simulated_clip(
        self,
        *,
        trigger_source: str = "simulation",
        triggered_by: str = "Demo Viewer (!clip)",
        note: str = "Simulated Valorant 4K Clutch",
    ) -> ClipRecord:
        """Generate a realistic synthetic 16:9 Valorant clip and run the real pipeline end-to-end."""
        RAW_CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        sim_path = RAW_CLIPS_DIR / f"sim_valorant_{int(time.time() * 1000)}.mp4"
        generate_synthetic_valorant_clip(sim_path, duration_sec=10.0)
        return self.ingest_raw_file(
            raw_path=sim_path,
            trigger_source=trigger_source,
            triggered_by=triggered_by,
            note=note,
        )

    def ingest_raw_file(
        self,
        *,
        raw_path: Path,
        trigger_source: str,
        triggered_by: str = "",
        note: str = "",
        start_sec: float = 0.0,
        end_sec: float | None = None,
        layout_preset_id: int | None = None,
        hype_score: int = 0,
        event_type: str = "highlight",
        title: str = "",
    ) -> ClipRecord:
        """Create a DB clip record from a local video file and enqueue it for AI + 9:16 rendering."""
        settings = self.db.get_effective_settings()
        info = probe_media(raw_path)
        actual_end = end_sec if (end_sec is not None and end_sec > start_sec) else info.duration_sec
        default_title = title or (
            note if note else f"Valorant Highlight ({trigger_source.replace('_', ' ').title()})"
        )
        clip = self.db.create_clip(
            trigger_source=trigger_source,
            triggered_by=triggered_by,
            note=note,
            raw_path=str(raw_path),
            duration_sec=info.duration_sec,
            start_sec=round(start_sec, 2),
            end_sec=round(min(info.duration_sec, actual_end), 2),
            layout_preset_id=layout_preset_id,
            title=default_title,
            hype_score=hype_score,
            event_type=event_type,
            captions_enabled=settings.captions_enabled_by_default,
        )
        self.hub.publish_sync("clip_created", clip.model_dump())
        self._enqueue_clip(clip.id)
        return clip

    def get_live_status(self) -> dict[str, Any]:
        settings = self.db.get_effective_settings()
        return {
            "obs": self.obs.get_status(),
            "chat": self.chat.get_status(),
            "kick_chat": self.kick_chat.get_status(),
            "hotkey": self.hotkey.get_status(),
            "voice": self.voice.get_status(),
            "last_raw_replay": self._last_raw_replay,
            "replay_config": {
                "replay_buffer_duration_sec": settings.obs_replay_buffer_duration_sec,
                "capture_duration_sec": settings.default_clip_duration_sec,
            },
        }
