"""Live Control Center endpoints (OBS, YouTube Live Chat, Hotkey, Worker pause, Simulation)."""

from __future__ import annotations

import logging
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..models import ChatConnectRequest, KickConnectRequest, ManualClipRequest
from ..pipeline.renderer import detect_available_encoder
from ..publishers.discord_webhook import send_discord_going_live
from ..state import AppContext
from ..triggers.voice_listener import list_input_microphones

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/live", tags=["live"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


class ObsConnectBody(BaseModel):
    host: str | None = None
    port: int | None = None
    password: str | None = None


class ChatSimBody(BaseModel):
    author: str = "ValorantFan99"
    message: str = "!clip insane 4k clutch"


class WorkerPauseBody(BaseModel):
    paused: bool


class VoiceToggleBody(BaseModel):
    enabled: bool


class VoiceSimBody(BaseModel):
    text: str = "Bro insane clutch, clip that!"


class ReplayConfigBody(BaseModel):
    replay_buffer_duration_sec: int | None = None
    capture_duration_sec: int | None = None
    apply_to_obs: bool = True


@router.get("/status")
def get_live_status(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    live = ctx.coordinator.get_live_status()
    return {
        **live,
        "worker": ctx.worker.get_status(),
        "encoder": detect_available_encoder(settings.preferred_encoder),
        "quota": ctx.db.get_today_quota(),
    }


@router.post("/obs/connect")
def connect_obs(body: ObsConnectBody, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    host = body.host or settings.obs_host
    port = body.port or settings.obs_port
    password = body.password if body.password is not None else settings.obs_password
    status = ctx.coordinator.obs.connect(host=host, port=port, password=password)
    ctx.hub.publish_sync("obs_status", status)
    return status


@router.post("/obs/disconnect")
def disconnect_obs(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    ctx.coordinator.obs.disconnect()
    status = ctx.coordinator.obs.get_status()
    ctx.hub.publish_sync("obs_status", status)
    return status


@router.post("/obs/replay/start")
def start_replay_buffer(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    try:
        status = ctx.coordinator.obs.start_replay_buffer()
        ctx.hub.publish_sync("obs_status", status)
        return status
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/obs/replay/stop")
def stop_replay_buffer(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    try:
        status = ctx.coordinator.obs.stop_replay_buffer()
        ctx.hub.publish_sync("obs_status", status)
        return status
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/obs/replay/config")
def configure_replay_buffer(body: ReplayConfigBody, request: Request) -> dict[str, Any]:
    """Update OBS Replay Buffer duration (and/or clip capture seconds) and sync live with OBS."""
    ctx = _ctx(request)
    updates: dict[str, Any] = {}
    if body.replay_buffer_duration_sec is not None:
        updates["obs_replay_buffer_duration_sec"] = max(10, min(600, int(body.replay_buffer_duration_sec)))
    if body.capture_duration_sec is not None:
        updates["default_clip_duration_sec"] = max(5, min(300, int(body.capture_duration_sec)))

    settings = ctx.db.update_settings(updates) if updates else ctx.db.get_effective_settings()
    obs_sync: dict[str, Any] | None = None
    if body.apply_to_obs and body.replay_buffer_duration_sec is not None:
        obs_sync = ctx.coordinator.obs.set_replay_buffer_duration(
            settings.obs_replay_buffer_duration_sec,
            restart_if_active=True,
        )
        ctx.hub.publish_sync("obs_status", ctx.coordinator.obs.get_status())

    return {
        "replay_buffer_duration_sec": settings.obs_replay_buffer_duration_sec,
        "capture_duration_sec": settings.default_clip_duration_sec,
        "obs_sync": obs_sync,
        "obs": ctx.coordinator.obs.get_status(),
    }


@router.post("/raw-replay-now")
def trigger_raw_replay_now(request: Request) -> dict[str, Any]:
    """Save the raw OBS Replay Buffer without triggering automated clipping or rendering."""
    ctx = _ctx(request)
    try:
        return ctx.coordinator.trigger_raw_replay_save(triggered_by="Live Control Button")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/chat/connect")
def connect_chat(body: ChatConnectRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    try:
        status = ctx.coordinator.chat.start(body.stream_url_or_id)
        ctx.hub.publish_sync("chat_status", status)

        settings = ctx.db.get_effective_settings()
        if settings.discord_auto_live_alert and settings.discord_webhook_url.strip():
            vid = status.get("video_id") or ""
            stream_url = (
                f"https://www.youtube.com/watch?v={vid}"
                if vid
                else body.stream_url_or_id.strip()
            )

            def _notify_live() -> None:
                obs_frame = None
                try:
                    if ctx.coordinator.obs.get_status().get("connected"):
                        obs_frame = ctx.coordinator.obs.capture_live_frame()
                except Exception:
                    obs_frame = None
                try:
                    send_discord_going_live(
                        settings.discord_webhook_url,
                        stream_url=stream_url,
                        stream_title="LIVE Valorant Ranked Grind!",
                        custom_message=settings.discord_live_message,
                        role_ping=settings.discord_role_ping,
                        obs_frame_path=obs_frame,
                    )
                except Exception as exc:
                    logger.warning("Auto Discord Going Live alert failed: %s", exc)

            threading.Thread(target=_notify_live, daemon=True, name="discord-live-alert").start()

        return status
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/chat/disconnect")
def disconnect_chat(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    status = ctx.coordinator.chat.stop()
    ctx.hub.publish_sync("chat_status", status)
    return status


@router.post("/chat/simulate")
def simulate_chat_message(body: ChatSimBody, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    evt = ctx.coordinator.chat.inject_simulated_message(body.author, body.message)
    return {
        "triggered": evt is not None,
        "event": evt.__dict__ if evt else None,
        "velocity": ctx.coordinator.chat.analyzer.current_velocity(),
    }


@router.post("/kick/connect")
def connect_kick_chat(body: KickConnectRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    cid = body.chatroom_id
    if cid is None and settings.kick_chatroom_id.strip().isdigit():
        # Only apply saved override if connecting to the saved default channel
        if (
            settings.kick_channel_slug.strip()
            and body.channel_or_url.strip().lower().endswith(settings.kick_channel_slug.strip().lower())
        ):
            cid = int(settings.kick_chatroom_id.strip())
    try:
        status = ctx.coordinator.kick_chat.start(body.channel_or_url, chatroom_id=cid)
        ctx.hub.publish_sync("kick_chat_status", status)

        if settings.discord_auto_live_alert and settings.discord_webhook_url.strip():
            slug = status.get("channel_slug") or ""
            stream_url = f"https://kick.com/{slug}" if slug else body.channel_or_url.strip()
            live_title = status.get("stream_title") or "LIVE Valorant Ranked Grind!"

            def _notify_kick_live() -> None:
                obs_frame = None
                try:
                    if ctx.coordinator.obs.get_status().get("connected"):
                        obs_frame = ctx.coordinator.obs.capture_live_frame()
                except Exception:
                    obs_frame = None
                try:
                    send_discord_going_live(
                        settings.discord_webhook_url,
                        stream_url=stream_url,
                        stream_title=live_title,
                        custom_message=settings.discord_live_message,
                        role_ping=settings.discord_role_ping,
                        obs_frame_path=obs_frame,
                    )
                except Exception as exc:
                    logger.warning("Auto Discord Going Live (Kick) alert failed: %s", exc)

            threading.Thread(
                target=_notify_kick_live, daemon=True, name="discord-kick-live-alert"
            ).start()

        return status
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/kick/disconnect")
def disconnect_kick_chat(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    status = ctx.coordinator.kick_chat.stop()
    ctx.hub.publish_sync("kick_chat_status", status)
    return status


@router.post("/kick/simulate")
def simulate_kick_chat_message(body: ChatSimBody, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    evt = ctx.coordinator.kick_chat.inject_simulated_message(body.author, body.message)
    return {
        "triggered": evt is not None,
        "event": evt.__dict__ if evt else None,
        "velocity": ctx.coordinator.kick_chat.analyzer.current_velocity(),
    }


@router.post("/clip-now")
def trigger_manual_clip(body: ManualClipRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    try:
        clip = ctx.coordinator.trigger_live_capture(
            trigger_source="manual",
            triggered_by=body.triggered_by,
            note=body.note,
        )
        return clip.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/simulate-clip")
def trigger_simulated_clip(body: ManualClipRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    clip = ctx.coordinator.trigger_simulated_clip(
        trigger_source="simulation",
        triggered_by=body.triggered_by or "Demo Viewer (!clip)",
        note=body.note or "Simulated Valorant 4K Clutch",
    )
    return clip.model_dump()


@router.post("/worker/pause")
def toggle_worker_pause(body: WorkerPauseBody, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    return ctx.worker.set_paused(body.paused)


@router.get("/voice/devices")
def get_voice_devices() -> list[dict[str, Any]]:
    return list_input_microphones()


@router.post("/voice/toggle")
def toggle_voice_clipping(body: VoiceToggleBody, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    ctx.db.update_settings({"voice_clip_enabled": body.enabled})
    ctx.coordinator.sync_settings_from_db()
    status = ctx.coordinator.voice.get_status()
    ctx.hub.publish_sync("voice_status", status)
    return status


@router.post("/voice/simulate")
def simulate_voice_command(body: VoiceSimBody, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    return ctx.coordinator.voice.simulate_phrase(body.text)
