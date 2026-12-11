"""Clips Review Queue, metadata/trim editing, re-rendering, and social publishing routes."""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from ..config import CAPTIONS_DIR, FRAMES_DIR, RAW_CLIPS_DIR, TEMP_DIR, THUMBS_DIR
from ..models import (
    ClipCoverGenerateRequest,
    ClipRecord,
    ClipUpdateRequest,
    PublishRequest,
    ThumbnailRefineRequest,
)
from ..pipeline.captions import transcribe_with_faster_whisper
from ..pipeline.esports_compositor import (
    art_direct_thumbnail_with_gemini,
    compose_pro_esports_thumbnail,
)
from ..pipeline.gemini_analyzer import transcribe_clip_with_gemini
from ..pipeline.renderer import extract_analysis_proxy, extract_thumbnail
from ..pipeline.thumbnail_generator import (
    extract_clip_reference_frames,
    generate_ai_thumbnail,
    refine_ai_thumbnail,
    resolve_significant_moment_sec,
    save_uploaded_9x16_cover,
)
from ..pipeline.vod_scanner import slice_media_segment
from ..publishers.discord_webhook import send_discord_clip_drop
from ..publishers.instagram_reels import publish_instagram_reel
from ..publishers.youtube_shorts import upload_youtube_short
from ..state import AppContext

router = APIRouter(prefix="/api/clips", tags=["clips"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("")
def list_clips(
    request: Request,
    status: str = Query(default="all"),
    sort_by: str = Query(default="newest"),
) -> list[dict[str, Any]]:
    ctx = _ctx(request)
    return [c.model_dump() for c in ctx.db.list_clips(status=status, sort_by=sort_by)]


@router.post("/upload")
async def upload_raw_clip(
    request: Request,
    file: UploadFile = File(...),
    note: str = Query(default="Uploaded clip"),
) -> dict[str, Any]:
    ctx = _ctx(request)
    RAW_CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload.mp4").name.replace(" ", "_")
    dest = RAW_CLIPS_DIR / f"upload_{int(time.time())}_{safe_name}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    try:
        clip = ctx.coordinator.ingest_raw_file(
            raw_path=dest,
            trigger_source="manual",
            triggered_by="Manual Upload",
            note=note,
        )
        return clip.model_dump()
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{clip_id}")
def get_clip(clip_id: int, request: Request) -> dict[str, Any]:
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    return clip.model_dump()


@router.patch("/{clip_id}")
def update_clip(clip_id: int, body: ClipUpdateRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    existing = ctx.db.get_clip(clip_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Clip not found")
    updates = body.model_dump(exclude_unset=True)
    updated = ctx.db.update_clip(clip_id, **updates)
    assert updated is not None
    ctx.hub.publish_sync("clip_updated", updated.model_dump())
    return updated.model_dump()


@router.post("/{clip_id}/rerender")
def rerender_clip(clip_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    ctx.worker.enqueue(clip_id, render_only=True)
    updated = ctx.db.get_clip(clip_id)
    assert updated is not None
    return updated.model_dump()


@router.post("/{clip_id}/reanalyze")
def reanalyze_clip(clip_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    ctx.worker.enqueue(clip_id, render_only=False)
    updated = ctx.db.get_clip(clip_id)
    assert updated is not None
    return updated.model_dump()


@router.post("/{clip_id}/generate-captions")
def generate_clip_captions(clip_id: int, request: Request) -> dict[str, Any]:
    """Generate/regenerate word-level captions for a clip's trimmed window immediately."""
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip or not Path(clip.raw_path).exists():
        raise HTTPException(status_code=404, detail="Clip raw file not found")

    settings = ctx.db.get_effective_settings()
    raw_path = Path(clip.raw_path)
    end_sec = clip.end_sec if clip.end_sec > clip.start_sec else None
    segments = []

    try:
        if settings.default_caption_engine in {"auto", "whisper"}:
            try:
                segments = transcribe_with_faster_whisper(
                    raw_path,
                    language_style=settings.content_language_style,
                    start_sec=clip.start_sec,
                    end_sec=end_sec,
                )
            except Exception:
                segments = []

        if not segments and settings.gemini_api_key and settings.default_caption_engine in {"auto", "gemini"}:
            proxy_path = TEMP_DIR / f"manual_cap_{clip_id}_{int(time.time())}.mp4"
            try:
                dur = max(1.0, clip.end_sec - clip.start_sec) if clip.end_sec > clip.start_sec else None
                extract_analysis_proxy(raw_path, proxy_path, start_sec=clip.start_sec, duration_sec=dur)
                raw_segs = transcribe_clip_with_gemini(
                    proxy_path,
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_model,
                    language_style=settings.content_language_style,
                )
                from ..models import CaptionSegment

                segments = [
                    CaptionSegment(
                        start=round(s.start + clip.start_sec, 3),
                        end=round(s.end + clip.start_sec, 3),
                        text=s.text,
                    )
                    for s in raw_segs
                ]
            finally:
                proxy_path.unlink(missing_ok=True)

        updated = ctx.db.update_clip(
            clip_id,
            transcript=segments,
            captions_enabled=True,
        )
        assert updated is not None
        ctx.hub.publish_sync("clip_updated", updated.model_dump())
        return updated.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{clip_id}/publish")
def publish_clip(clip_id: int, body: PublishRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if not clip.rendered_path or not Path(clip.rendered_path).exists():
        raise HTTPException(status_code=400, detail="Clip is not rendered yet")

    settings = ctx.db.get_effective_settings()
    ctx.db.update_clip(clip_id, status="publishing")
    ctx.hub.publish_sync("clip_updated", ctx.db.get_clip(clip_id).model_dump())  # type: ignore

    results: dict[str, Any] = {}
    errors: dict[str, str] = {}
    cover_file = (
        clip.ai_cover_path
        if clip.use_ai_cover and clip.ai_cover_path and Path(clip.ai_cover_path).exists()
        else None
    )

    if "youtube" in body.platforms:
        try:
            res = upload_youtube_short(
                video_path=clip.rendered_path,
                title=clip.title,
                description=clip.description,
                hashtags=clip.hashtags,
                privacy_status=body.privacy_status or settings.youtube_default_privacy,
                publish_at_iso=body.schedule_iso,
                thumbnail_path=cover_file,
            )
            ctx.db.record_upload_quota("youtube")
            ctx.db.update_clip(
                clip_id,
                youtube_video_id=res["video_id"],
                youtube_url=res["url"],
                youtube_status="published",
            )
            results["youtube"] = res
        except Exception as exc:
            errors["youtube"] = str(exc)
            ctx.db.update_clip(clip_id, youtube_status=f"failed: {exc}")

    if "instagram" in body.platforms:
        try:
            res = publish_instagram_reel(
                video_path=clip.rendered_path,
                caption=f"{clip.title}\n\n{clip.description}".strip(),
                hashtags=clip.hashtags,
                settings=settings,
                stager=ctx.stager,
                cover_path=cover_file,
            )
            ctx.db.record_upload_quota("instagram")
            ctx.db.update_clip(
                clip_id,
                instagram_media_id=res["media_id"],
                instagram_url=res["url"],
                instagram_status="published",
            )
            results["instagram"] = res
        except Exception as exc:
            errors["instagram"] = str(exc)
            ctx.db.update_clip(clip_id, instagram_status=f"failed: {exc}")

    final_status = "published" if results else "ready"
    updated = ctx.db.update_clip(clip_id, status=final_status)
    assert updated is not None
    ctx.hub.publish_sync("clip_updated", updated.model_dump())

    discord_notified = False
    if (
        results
        and settings.discord_auto_drop_enabled
        and settings.discord_webhook_url.strip()
        and not body.schedule_iso
    ):
        try:
            send_discord_clip_drop(
                settings.discord_webhook_url,
                updated,
                youtube_url=results.get("youtube", {}).get("url"),
                instagram_url=results.get("instagram", {}).get("url"),
                role_ping=settings.discord_role_ping,
            )
            discord_notified = True
        except Exception:
            discord_notified = False

    if errors and not results:
        raise HTTPException(status_code=400, detail=errors)
    return {
        "clip": updated.model_dump(),
        "results": results,
        "errors": errors,
        "discord_notified": discord_notified,
    }


@router.delete("/{clip_id}")
def delete_clip(clip_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    for p_str in (clip.rendered_path, clip.thumbnail_path, clip.ai_cover_path):
        if p_str:
            Path(p_str).unlink(missing_ok=True)
    (CAPTIONS_DIR / f"clip_{clip_id}.ass").unlink(missing_ok=True)

    # Delete raw file only if inside managed data/raw folder
    raw_p = Path(clip.raw_path)
    try:
        if RAW_CLIPS_DIR.resolve() in raw_p.resolve().parents:
            raw_p.unlink(missing_ok=True)
    except Exception:
        pass

    ctx.db.delete_clip(clip_id)
    ctx.hub.publish_sync("clip_deleted", {"id": clip_id})
    return {"deleted": True, "id": clip_id}


def _safe_download_stem(clip: ClipRecord) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (clip.title or "").strip()).strip("_")[:48]
    return f"ClipForge_{clip.id}_{slug}" if slug else f"ClipForge_Clip_{clip.id}"


@router.get("/{clip_id}/download/edited")
def download_edited_clip(clip_id: int, request: Request):
    """Download the rendered, cropped 9:16 edited clip as an attachment."""
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip or not clip.rendered_path or not Path(clip.rendered_path).exists():
        raise HTTPException(status_code=404, detail="Edited 9:16 clip is not rendered yet")
    filename = f"{_safe_download_stem(clip)}_9x16_edited.mp4"
    return FileResponse(
        clip.rendered_path,
        media_type="video/mp4",
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{clip_id}/download/raw")
def download_raw_clip(
    clip_id: int,
    request: Request,
    trimmed: bool = Query(default=False),
):
    """Download the raw source clip (full replay or trimmed to the clip's start/end window)."""
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip or not Path(clip.raw_path).exists():
        raise HTTPException(status_code=404, detail="Raw source clip not found")

    raw_path = Path(clip.raw_path)
    stem = _safe_download_stem(clip)

    if (
        trimmed
        and clip.end_sec > clip.start_sec + 0.5
        and (clip.start_sec > 0.2 or (clip.duration_sec > 0 and clip.end_sec < clip.duration_sec - 0.5))
    ):
        trim_tag = f"{int(round(clip.start_sec * 10))}_{int(round(clip.end_sec * 10))}"
        out_trim = TEMP_DIR / "downloads" / f"clip_{clip_id}_raw_trim_{trim_tag}.mp4"
        if not out_trim.exists():
            try:
                slice_media_segment(
                    raw_path,
                    out_trim,
                    start_sec=clip.start_sec,
                    end_sec=clip.end_sec,
                )
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Failed to trim raw clip: {exc}") from exc
        filename = f"{stem}_raw_trimmed.mp4"
        return FileResponse(
            out_trim,
            media_type="video/mp4",
            filename=filename,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    ext = raw_path.suffix.lower() if raw_path.suffix else ".mp4"
    media = "video/x-matroska" if ext == ".mkv" else "video/mp4"
    filename = f"{stem}_raw{ext}"
    return FileResponse(
        raw_path,
        media_type=media,
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{clip_id}/video")
def stream_rendered_video(clip_id: int, request: Request):
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip or not clip.rendered_path or not Path(clip.rendered_path).exists():
        raise HTTPException(status_code=404, detail="Rendered 9:16 video not found")
    return FileResponse(
        clip.rendered_path,
        media_type="video/mp4",
        filename=f"clipforge_{clip_id}_9x16.mp4",
    )


@router.get("/{clip_id}/raw")
def stream_raw_video(clip_id: int, request: Request):
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip or not Path(clip.raw_path).exists():
        raise HTTPException(status_code=404, detail="Raw video not found")
    return FileResponse(clip.raw_path, media_type="video/mp4")


@router.get("/{clip_id}/thumbnail")
def get_clip_thumbnail(clip_id: int, request: Request):
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip or not clip.thumbnail_path or not Path(clip.thumbnail_path).exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    return FileResponse(clip.thumbnail_path, media_type="image/jpeg")


@router.get("/{clip_id}/ai-cover")
def get_clip_ai_cover(clip_id: int, request: Request):
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip or not clip.ai_cover_path or not Path(clip.ai_cover_path).exists():
        raise HTTPException(status_code=404, detail="AI Cover not generated yet")
    return FileResponse(
        clip.ai_cover_path,
        media_type="image/jpeg",
        filename=f"clipforge_{clip_id}_cover_9x16.jpg",
    )


@router.post("/{clip_id}/generate-cover")
def generate_clip_ai_cover(
    clip_id: int,
    body: ClipCoverGenerateRequest,
    request: Request,
) -> dict[str, Any]:
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip or not Path(clip.raw_path).exists():
        raise HTTPException(status_code=404, detail="Clip raw file not found")

    settings = ctx.db.get_effective_settings()
    preset = (
        ctx.db.get_preset(clip.layout_preset_id)
        if clip.layout_preset_id
        else ctx.db.get_default_preset()
    ) or ctx.db.get_default_preset()

    peak_t = resolve_significant_moment_sec(
        clip.raw_path,
        start_sec=clip.start_sec,
        end_sec=clip.end_sec if clip.end_sec > clip.start_sec else clip.duration_sec,
        explicit_frame_sec=body.frame_sec,
        peak_moment_sec=clip.peak_moment_sec,
    )
    ref_dir = TEMP_DIR / f"clip_cover_ref_{clip_id}_{int(time.time())}"
    hook_text = (body.hook_text or clip.thumbnail_hook or clip.caption_hook or "BHAI 1v4?!").strip()
    out_cover = THUMBS_DIR / f"clip_{clip_id}_ai_cover.jpg"

    try:
        gp_frame, fc_frame = extract_clip_reference_frames(
            clip.raw_path,
            preset,
            at_sec=peak_t,
            out_dir=ref_dir,
            prefix=f"c{clip_id}",
            crop_gameplay_only=not body.include_facecam,
        )
        interaction_id: str | None = None
        chosen_engine = (
            "pro_esports"
            if body.use_fallback_local
            else (settings.thumbnail_engine if body.engine_mode == "auto" else body.engine_mode)
        )
        has_cf = bool(settings.cloudflare_account_id and settings.cloudflare_api_token)
        if body.engine_mode == "auto" and chosen_engine == "pro_esports" and has_cf:
            chosen_engine = "cloudflare_flux"

        badge_text = body.badge_text.strip() or (
            clip.valorant_tags[0] if clip.valorant_tags else ""
        )

        if chosen_engine == "gemini_nano_banana" and settings.gemini_api_key:
            try:
                _saved, interaction_id, _prompt = generate_ai_thumbnail(
                    gameplay_frame_path=gp_frame,
                    facecam_frame_path=fc_frame if body.include_facecam else None,
                    output_path=out_cover,
                    hook_text=hook_text,
                    aspect_ratio="9:16",
                    style_preset=body.style_preset,
                    language_style=settings.content_language_style,
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_image_model,
                    extra_instructions=body.extra_instructions,
                )
            except Exception as ai_exc:
                err_str = str(ai_exc)
                if "429" in err_str or "too_many_requests" in err_str or "limit: 0" in err_str:
                    compose_pro_esports_thumbnail(
                        gameplay_frame_path=gp_frame,
                        facecam_frame_path=fc_frame if body.include_facecam else None,
                        output_path=out_cover,
                        hook_text=hook_text,
                        aspect_ratio="9:16",
                        style_preset=body.style_preset,
                        badge_text=badge_text,
                        include_facecam=body.include_facecam,
                        use_ai_cutout=body.use_ai_cutout,
                        cloudflare_account_id=settings.cloudflare_account_id,
                        cloudflare_api_token=settings.cloudflare_api_token,
                        use_cloudflare_flux_backdrop=has_cf,
                        flux_prompt_override=body.extra_instructions,
                    )
                else:
                    raise
        else:
            compose_pro_esports_thumbnail(
                gameplay_frame_path=gp_frame,
                facecam_frame_path=fc_frame if body.include_facecam else None,
                output_path=out_cover,
                hook_text=hook_text,
                aspect_ratio="9:16",
                style_preset=body.style_preset,
                badge_text=badge_text,
                include_facecam=body.include_facecam,
                use_ai_cutout=body.use_ai_cutout,
                cloudflare_account_id=settings.cloudflare_account_id,
                cloudflare_api_token=settings.cloudflare_api_token,
                use_cloudflare_flux_backdrop=(chosen_engine == "cloudflare_flux" and has_cf),
                flux_prompt_override=body.extra_instructions,
            )

        updated = ctx.db.update_clip(
            clip_id,
            thumbnail_hook=hook_text,
            peak_moment_sec=peak_t,
            ai_cover_path=str(out_cover),
            cover_interaction_id=interaction_id,
            use_ai_cover=True,
        )
        assert updated is not None
        ctx.hub.publish_sync("clip_updated", updated.model_dump())
        return updated.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        shutil.rmtree(ref_dir, ignore_errors=True)


@router.post("/{clip_id}/upload-cover")
async def upload_clip_custom_cover(
    clip_id: int,
    request: Request,
    file: UploadFile = File(...),
    fit_mode: str = Query(default="cover"),
) -> dict[str, Any]:
    """Upload a custom 9:16 cover image (PNG/JPG/WebP) for a clip and auto-attach on publish."""
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    ext = Path(file.filename or "cover.jpg").suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(
            status_code=400,
            detail="Unsupported image format. Upload a .png, .jpg, .jpeg, or .webp image.",
        )

    raw_bytes = await file.read()
    mode = "contain_blur" if fit_mode == "contain_blur" else "cover"
    out_cover = THUMBS_DIR / f"clip_{clip_id}_ai_cover.jpg"
    try:
        save_uploaded_9x16_cover(raw_bytes, out_cover, fit_mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated = ctx.db.update_clip(
        clip_id,
        ai_cover_path=str(out_cover),
        cover_interaction_id=None,
        use_ai_cover=True,
    )
    assert updated is not None
    ctx.hub.publish_sync("clip_updated", updated.model_dump())
    return updated.model_dump()


@router.delete("/{clip_id}/cover")
def remove_clip_cover(clip_id: int, request: Request) -> dict[str, Any]:
    """Remove a clip's custom or AI-generated 9:16 cover image."""
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if clip.ai_cover_path:
        Path(clip.ai_cover_path).unlink(missing_ok=True)
    updated = ctx.db.update_clip(
        clip_id,
        ai_cover_path=None,
        cover_interaction_id=None,
        use_ai_cover=False,
    )
    assert updated is not None
    ctx.hub.publish_sync("clip_updated", updated.model_dump())
    return updated.model_dump()


@router.post("/{clip_id}/refine-cover")
def refine_clip_ai_cover(
    clip_id: int,
    body: ThumbnailRefineRequest,
    request: Request,
) -> dict[str, Any]:
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if not clip.cover_interaction_id:
        raise HTTPException(
            status_code=400,
            detail="Generate a Gemini AI Cover first before running conversational refinement.",
        )

    settings = ctx.db.get_effective_settings()
    out_cover = THUMBS_DIR / f"clip_{clip_id}_ai_cover.jpg"
    try:
        _saved, new_int_id = refine_ai_thumbnail(
            previous_interaction_id=clip.cover_interaction_id,
            instruction=body.instruction,
            output_path=out_cover,
            aspect_ratio="9:16",
            api_key=settings.gemini_api_key,
            model=settings.gemini_image_model,
        )
        updated = ctx.db.update_clip(
            clip_id,
            ai_cover_path=str(out_cover),
            cover_interaction_id=new_int_id,
            use_ai_cover=True,
        )
        assert updated is not None
        ctx.hub.publish_sync("clip_updated", updated.model_dump())
        return updated.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{clip_id}/frame")
def get_clip_source_frame(clip_id: int, request: Request):
    """Extract a 16:9 frame from a clip's raw video for use inside the Layout Designer."""
    clip = _ctx(request).db.get_clip(clip_id)
    if not clip or not Path(clip.raw_path).exists():
        raise HTTPException(status_code=404, detail="Raw clip not found")
    out_frame = FRAMES_DIR / f"clip_{clip_id}_frame.jpg"
    if not out_frame.exists():
        extract_thumbnail(
            clip.raw_path,
            out_frame,
            at_sec=max(0.5, clip.duration_sec * 0.4),
            width=1280,
        )
    return FileResponse(out_frame, media_type="image/jpeg")
