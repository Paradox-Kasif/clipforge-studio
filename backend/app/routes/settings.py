"""Settings, OAuth integration, Instagram health check, and signed public media routes."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from ..config import TOKENS_DIR
from ..models import DiscordLiveAlertRequest, SettingsPatchRequest, VideoOverlayItem
from ..pipeline.bgm_engine import BGM_DIR, list_available_bgm_tracks, resolve_bgm_path
from ..pipeline.intro_sfx import (
    delete_custom_intro_audio,
    delete_custom_outro_audio,
    ensure_intro_sfx_wav,
    list_intro_audio_tracks,
    list_outro_audio_tracks,
    resolve_intro_audio_path,
    resolve_outro_audio_path,
    save_custom_intro_audio,
    save_custom_outro_audio,
)
from ..pipeline.renderer import INTRO_TRANSITIONS, OUTRO_TRANSITIONS
from ..pipeline.overlays import (
    delete_overlay_asset,
    list_overlay_assets,
    resolve_overlay_asset_path,
    save_overlay_asset,
)
from ..publishers.discord_webhook import send_discord_going_live, test_discord_webhook
from ..publishers.instagram_reels import check_instagram_connection
from ..publishers.youtube_shorts import (
    complete_youtube_oauth,
    create_youtube_auth_url,
    disconnect_youtube,
    get_youtube_auth_status,
)
from ..state import AppContext
from ..triggers.hotkey_listener import normalize_hotkey_combo

router = APIRouter(tags=["settings"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("/api/settings")
def get_settings(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    return {
        "settings": settings.to_public_dict(),
        "quota": ctx.db.get_today_quota(),
        "youtube": get_youtube_auth_status(settings.youtube_client_secrets_path),
        "instagram": {
            "configured": bool(settings.instagram_user_id and settings.instagram_access_token),
            "cloudflared_available": ctx.stager.tunnel.is_available(),
        },
        "gemini": {
            "configured": bool(settings.gemini_api_key),
            "model": settings.gemini_model,
        },
        "discord": {
            "configured": bool(settings.discord_webhook_url.strip()),
            "auto_drop": settings.discord_auto_drop_enabled,
            "auto_live_alert": settings.discord_auto_live_alert,
        },
    }


@router.patch("/api/settings")
def patch_settings(body: SettingsPatchRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    current = ctx.db.get_effective_settings()
    updates = dict(body.updates)

    # Normalize and validate hotkey combos before persisting
    for key in ("hotkey_combo", "raw_replay_hotkey_combo"):
        if key in updates and isinstance(updates[key], str) and updates[key].strip():
            try:
                updates[key] = normalize_hotkey_combo(updates[key])
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    next_auto_on = bool(updates.get("hotkey_enabled", current.hotkey_enabled))
    next_raw_on = bool(updates.get("raw_replay_hotkey_enabled", current.raw_replay_hotkey_enabled))
    next_auto_combo = str(updates.get("hotkey_combo", current.hotkey_combo))
    next_raw_combo = str(updates.get("raw_replay_hotkey_combo", current.raw_replay_hotkey_combo))
    if next_auto_on and next_raw_on and next_auto_combo == next_raw_combo:
        raise HTTPException(
            status_code=400,
            detail="Auto-Clip Hotkey and Raw Replay Hotkey cannot use the same key combination.",
        )

    if "obs_replay_buffer_duration_sec" in updates:
        updates["obs_replay_buffer_duration_sec"] = max(
            10, min(600, int(updates["obs_replay_buffer_duration_sec"]))
        )
    if "default_clip_duration_sec" in updates:
        updates["default_clip_duration_sec"] = max(
            5, min(300, int(updates["default_clip_duration_sec"]))
        )

    settings = ctx.db.update_settings(updates)
    ctx.coordinator.sync_settings_from_db()
    return {"settings": settings.to_public_dict()}


@router.post("/api/settings/youtube/upload-secrets")
async def upload_youtube_client_secrets(
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    ctx = _ctx(request)
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    dest = TOKENS_DIR / "client_secrets.json"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    ctx.db.update_settings({"youtube_client_secrets_path": "data/tokens/client_secrets.json"})
    return get_youtube_auth_status("data/tokens/client_secrets.json")


@router.get("/api/settings/youtube/auth-url")
def youtube_auth_url(request: Request) -> dict[str, str]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    redirect_uri = str(request.base_url).rstrip("/") + "/api/settings/youtube/callback"
    try:
        url, state = create_youtube_auth_url(settings.youtube_client_secrets_path, redirect_uri)
        return {"auth_url": url, "state": state, "redirect_uri": redirect_uri}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/settings/youtube/callback", response_class=HTMLResponse)
def youtube_oauth_callback(
    request: Request,
    code: str = Query(...),
    state: str | None = Query(default=None),
) -> str:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    redirect_uri = str(request.base_url).rstrip("/") + "/api/settings/youtube/callback"
    try:
        status = complete_youtube_oauth(
            settings.youtube_client_secrets_path,
            redirect_uri,
            code,
            state=state,
        )
        channel = status.get("channel_title") or "your YouTube channel"
        return f"""
        <html><body style="font-family:sans-serif;background:#0b0e14;color:#f8fafc;padding:40px;text-align:center;">
          <h2 style="color:#10b981;">YouTube Connected Successfully!</h2>
          <p>Authorized channel: <strong>{channel}</strong></p>
          <p>You can close this tab and return to ClipForge Studio.</p>
          <script>if (window.opener) window.opener.postMessage({{type:'youtube_oauth_done'}}, '*');</script>
        </body></html>
        """
    except Exception as exc:
        return f"""
        <html><body style="font-family:sans-serif;background:#0b0e14;color:#f8fafc;padding:40px;text-align:center;">
          <h2 style="color:#ff4655;">YouTube Authorization Failed</h2>
          <p>{exc}</p>
        </body></html>
        """


@router.post("/api/settings/youtube/disconnect")
def youtube_disconnect(request: Request) -> dict[str, Any]:
    disconnect_youtube()
    settings = _ctx(request).db.get_effective_settings()
    return get_youtube_auth_status(settings.youtube_client_secrets_path)


@router.get("/api/settings/instagram/test")
def test_instagram(request: Request) -> dict[str, Any]:
    settings = _ctx(request).db.get_effective_settings()
    return check_instagram_connection(settings)


@router.get("/api/settings/bgm")
def list_bgm_tracks(request: Request) -> dict[str, Any]:
    settings = _ctx(request).db.get_effective_settings()
    return {
        "tracks": list_available_bgm_tracks(),
        "active_track": settings.bgm_track,
    }


@router.get("/api/settings/bgm/preview")
def preview_bgm_track(track_id: str = Query(...)):
    """Stream a built-in or uploaded custom BGM track for in-browser listening."""
    audio_path = resolve_bgm_path(track_id)
    if not audio_path or not audio_path.exists():
        raise HTTPException(status_code=404, detail="BGM track not found or disabled")
    ext_map = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
    }
    media_type = ext_map.get(audio_path.suffix.lower(), "audio/wav")
    return FileResponse(audio_path, media_type=media_type)


@router.get("/api/settings/sfx/{preset_id}/preview")
def preview_intro_sfx(preset_id: str):
    """Stream a synthesized or custom intro audio file for in-browser listening."""
    sfx_path = ensure_intro_sfx_wav(preset_id)
    if not sfx_path or not sfx_path.exists():
        raise HTTPException(status_code=404, detail="Sound effect preset not found or disabled")
    ext_map = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
    }
    return FileResponse(sfx_path, media_type=ext_map.get(sfx_path.suffix.lower(), "audio/wav"))


@router.get("/api/settings/transitions")
def list_video_transitions(request: Request) -> dict[str, Any]:
    """Return all available intro and outro video transitions."""
    settings = _ctx(request).db.get_effective_settings()
    return {
        "intro": INTRO_TRANSITIONS,
        "outro": OUTRO_TRANSITIONS,
        "active_intro": settings.intro_effect_style if settings.intro_effect_enabled else "none",
        "active_outro": settings.outro_effect_style if settings.outro_effect_enabled else "none",
    }


@router.get("/api/settings/audio/intro")
def list_intro_audio(request: Request) -> dict[str, Any]:
    settings = _ctx(request).db.get_effective_settings()
    return {
        "tracks": list_intro_audio_tracks(),
        "active_track": settings.intro_sfx_preset if settings.intro_sfx_enabled else "none",
    }


@router.get("/api/settings/audio/intro/preview")
def preview_intro_audio_query(track_id: str = Query(...)):
    audio_path = resolve_intro_audio_path(track_id)
    if not audio_path or not audio_path.exists():
        raise HTTPException(status_code=404, detail="Intro audio track not found or disabled")
    ext_map = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".ogg": "audio/ogg"}
    return FileResponse(audio_path, media_type=ext_map.get(audio_path.suffix.lower(), "audio/wav"))


@router.post("/api/settings/audio/intro/upload")
async def upload_custom_intro_audio_route(
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    try:
        track_id = save_custom_intro_audio(file.filename or "intro.mp3", file.file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _ctx(request).db.update_settings({"intro_sfx_preset": track_id, "intro_sfx_enabled": True})
    return {
        "track_id": track_id,
        "tracks": list_intro_audio_tracks(),
    }


@router.delete("/api/settings/audio/intro/{filename}")
def delete_custom_intro_audio_route(filename: str, request: Request) -> dict[str, Any]:
    deleted = delete_custom_intro_audio(filename)
    if not deleted:
        raise HTTPException(status_code=404, detail="Custom intro audio not found")
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    if settings.intro_sfx_preset == f"custom:{filename}":
        ctx.db.update_settings({"intro_sfx_preset": "esports_whoosh_pop"})
    return {"deleted": True, "filename": filename, "tracks": list_intro_audio_tracks()}


@router.get("/api/settings/audio/outro")
def list_outro_audio(request: Request) -> dict[str, Any]:
    settings = _ctx(request).db.get_effective_settings()
    return {
        "tracks": list_outro_audio_tracks(),
        "active_track": settings.outro_audio_track if settings.outro_audio_enabled else "none",
    }


@router.get("/api/settings/audio/outro/preview")
def preview_outro_audio_query(track_id: str = Query(...)):
    audio_path = resolve_outro_audio_path(track_id)
    if not audio_path or not audio_path.exists():
        raise HTTPException(status_code=404, detail="Outro audio track not found or disabled")
    ext_map = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".ogg": "audio/ogg"}
    return FileResponse(audio_path, media_type=ext_map.get(audio_path.suffix.lower(), "audio/wav"))


@router.post("/api/settings/audio/outro/upload")
async def upload_custom_outro_audio_route(
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    try:
        track_id = save_custom_outro_audio(file.filename or "outro.mp3", file.file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _ctx(request).db.update_settings({"outro_audio_track": track_id, "outro_audio_enabled": True})
    return {
        "track_id": track_id,
        "tracks": list_outro_audio_tracks(),
    }


@router.delete("/api/settings/audio/outro/{filename}")
def delete_custom_outro_audio_route(filename: str, request: Request) -> dict[str, Any]:
    deleted = delete_custom_outro_audio(filename)
    if not deleted:
        raise HTTPException(status_code=404, detail="Custom outro audio not found")
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    if settings.outro_audio_track == f"custom:{filename}":
        ctx.db.update_settings({"outro_audio_track": "none", "outro_audio_enabled": False})
    return {"deleted": True, "filename": filename, "tracks": list_outro_audio_tracks()}


@router.post("/api/settings/bgm/upload")
async def upload_custom_bgm(
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    orig_name = Path(file.filename or "bgm.mp3").name
    ext = Path(orig_name).suffix.lower()
    if ext not in {".mp3", ".wav", ".m4a", ".ogg"}:
        raise HTTPException(
            status_code=400,
            detail="Unsupported audio format. Upload an .mp3, .wav, .m4a, or .ogg file.",
        )
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(orig_name).stem).strip("._") or "track"
    BGM_DIR.mkdir(parents=True, exist_ok=True)
    dest = BGM_DIR / f"custom_{safe_stem}{ext}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    track_id = f"custom:{dest.name}"
    _ctx(request).db.update_settings({"bgm_track": track_id, "bgm_enabled": True})
    return {
        "track_id": track_id,
        "tracks": list_available_bgm_tracks(),
    }


class DefaultOverlaysBody(BaseModel):
    overlays: list[VideoOverlayItem]


@router.get("/api/settings/overlays")
def get_overlay_assets_and_defaults(request: Request) -> dict[str, Any]:
    """List uploaded brand logos/images plus saved global default overlays."""
    settings = _ctx(request).db.get_effective_settings()
    defaults: list[dict[str, Any]] = []
    try:
        raw = json.loads(settings.default_overlays_json or "[]")
        if isinstance(raw, list):
            defaults = [VideoOverlayItem(**item).model_dump() for item in raw]
    except Exception:
        defaults = []
    return {
        "assets": list_overlay_assets(),
        "default_overlays": defaults,
    }


@router.post("/api/settings/overlays/upload")
async def upload_overlay_asset(
    file: UploadFile = File(...),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    try:
        asset = save_overlay_asset(file.filename or "logo.png", raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "asset": asset,
        "assets": list_overlay_assets(),
    }


@router.get("/api/settings/overlays/file/{filename}")
def get_overlay_asset_file(filename: str):
    path = resolve_overlay_asset_path(filename)
    if not path:
        raise HTTPException(status_code=404, detail="Overlay asset not found")
    ext = path.suffix.lower()
    media_type = {
        ".png": "image/png",
        ".webp": "image/webp",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }.get(ext, "application/octet-stream")
    return FileResponse(path, media_type=media_type)


@router.delete("/api/settings/overlays/file/{filename}")
def remove_overlay_asset_file(filename: str) -> dict[str, Any]:
    deleted = delete_overlay_asset(filename)
    if not deleted:
        raise HTTPException(status_code=404, detail="Overlay asset not found")
    return {"deleted": True, "filename": filename, "assets": list_overlay_assets()}


@router.put("/api/settings/overlays/defaults")
def save_default_overlays(body: DefaultOverlaysBody, request: Request) -> dict[str, Any]:
    serialized = json.dumps([ov.model_dump() for ov in body.overlays])
    _ctx(request).db.update_settings({"default_overlays_json": serialized})
    return {
        "default_overlays": [ov.model_dump() for ov in body.overlays],
        "count": len(body.overlays),
    }


class DiscordTestBody(BaseModel):
    webhook_url: str | None = None


@router.post("/api/settings/discord/test")
def test_discord(request: Request, body: DiscordTestBody | None = None) -> dict[str, Any]:
    settings = _ctx(request).db.get_effective_settings()
    url = (body.webhook_url if body and body.webhook_url else settings.discord_webhook_url).strip()
    if not url:
        raise HTTPException(status_code=400, detail="Discord Webhook URL is empty. Save one first.")
    try:
        return test_discord_webhook(url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/settings/discord/going-live")
def send_going_live_alert(body: DiscordLiveAlertRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    url = settings.discord_webhook_url.strip()
    if not url:
        raise HTTPException(
            status_code=400,
            detail="Discord Webhook URL is not configured. Add it under Settings -> Discord.",
        )

    obs_frame: Path | None = None
    if body.attach_obs_frame:
        try:
            obs_status = ctx.coordinator.obs.get_status()
            if obs_status.get("connected"):
                obs_frame = ctx.coordinator.obs.capture_live_frame()
        except Exception:
            obs_frame = None

    try:
        res = send_discord_going_live(
            url,
            stream_url=body.stream_url,
            stream_title=body.stream_title,
            custom_message=body.custom_message or settings.discord_live_message,
            role_ping=settings.discord_role_ping,
            obs_frame_path=obs_frame,
        )
        return {**res, "attached_obs_frame": bool(obs_frame)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/public/media/{token}.mp4")
def serve_public_staged_media(token: str, request: Request):
    """Short-lived signed HTTPS video route pulled by Meta's Instagram Reels servers."""
    path = _ctx(request).stager.registry.resolve(token)
    if not path:
        raise HTTPException(status_code=404, detail="Media staging token invalid or expired")
    return FileResponse(path, media_type="video/mp4")


@router.get("/api/public/media/{token}.jpg")
def serve_public_staged_cover(token: str, request: Request):
    """Short-lived signed HTTPS JPEG cover_url route pulled by Meta's Instagram Reels servers."""
    path = _ctx(request).stager.registry.resolve(token)
    if not path:
        raise HTTPException(status_code=404, detail="Cover staging token invalid or expired")
    return FileResponse(path, media_type="image/jpeg")
