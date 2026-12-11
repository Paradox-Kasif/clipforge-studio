"""Standalone AI Viral Thumbnail & Reels Cover Studio endpoints (16:9 YouTube & 9:16 Reels)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from ..config import FRAMES_DIR, TEMP_DIR, THUMBS_DIR
from ..models import ThumbnailGenerateRequest, ThumbnailRefineRequest
from ..pipeline.esports_compositor import (
    art_direct_thumbnail_with_gemini,
    compose_pro_esports_thumbnail,
)
from ..pipeline.renderer import extract_thumbnail, generate_synthetic_valorant_clip
from ..pipeline.thumbnail_generator import (
    STYLE_PRESETS,
    crop_facecam_from_image,
    crop_gameplay_from_image,
    extract_clip_reference_frames,
    generate_ai_thumbnail,
    refine_ai_thumbnail,
    resolve_significant_moment_sec,
    save_uploaded_9x16_cover,
)
from ..state import AppContext

router = APIRouter(prefix="/api/thumbnails", tags=["thumbnails"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("/styles")
def list_thumbnail_styles() -> list[dict[str, str]]:
    return [
        {"id": key, "label": val["label"], "description": val["description"]}
        for key, val in STYLE_PRESETS.items()
    ]


@router.get("")
def list_generated_thumbnails(request: Request) -> list[dict[str, Any]]:
    return [t.model_dump() for t in _ctx(request).db.list_thumbnails()]


@router.post("/generate")
def generate_studio_thumbnail(
    body: ThumbnailGenerateRequest,
    request: Request,
) -> dict[str, Any]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    preset = ctx.db.get_default_preset()
    ref_dir = TEMP_DIR / f"studio_thumb_ref_{int(time.time() * 1000)}"
    ref_dir.mkdir(parents=True, exist_ok=True)

    try:
        gp_frame: Path
        fc_frame: Path | None = None
        source_frame_record = ""
        include_facecam = (
            (body.aspect_ratio == "16:9")
            if body.include_facecam is None
            else bool(body.include_facecam)
        )

        if body.source_type == "obs":
            raw_obs = ctx.coordinator.obs.capture_live_frame()
            source_frame_record = str(raw_obs)
            if include_facecam:
                gp_frame = raw_obs
                fc_frame = crop_facecam_from_image(raw_obs, preset, ref_dir / "obs_facecam.jpg")
            else:
                gp_frame = crop_gameplay_from_image(raw_obs, preset, ref_dir / "obs_gameplay.jpg")
        elif body.source_type == "clip":
            if not body.clip_id:
                raise HTTPException(status_code=400, detail="clip_id is required when source_type='clip'")
            clip = ctx.db.get_clip(body.clip_id)
            if not clip or not Path(clip.raw_path).exists():
                raise HTTPException(status_code=404, detail="Selected clip not found")
            clip_preset = (
                ctx.db.get_preset(clip.layout_preset_id)
                if clip.layout_preset_id
                else preset
            ) or preset
            peak_t = resolve_significant_moment_sec(
                clip.raw_path,
                start_sec=clip.start_sec,
                end_sec=clip.end_sec if clip.end_sec > clip.start_sec else clip.duration_sec,
                explicit_frame_sec=body.frame_sec,
                peak_moment_sec=clip.peak_moment_sec,
            )
            gp_frame, fc_frame = extract_clip_reference_frames(
                clip.raw_path,
                clip_preset,
                at_sec=peak_t,
                out_dir=ref_dir,
                prefix=f"clip_{clip.id}",
                crop_gameplay_only=not include_facecam,
            )
            source_frame_record = str(clip.raw_path)
        elif body.source_type == "frame":
            if not body.frame_filename:
                raise HTTPException(status_code=400, detail="frame_filename is required when source_type='frame'")
            raw_frame = FRAMES_DIR / Path(body.frame_filename).name
            if not raw_frame.exists():
                raise HTTPException(status_code=404, detail="Uploaded reference frame not found")
            source_frame_record = str(raw_frame)
            if include_facecam:
                gp_frame = raw_frame
                fc_frame = crop_facecam_from_image(raw_frame, preset, ref_dir / "frame_facecam.jpg")
            else:
                gp_frame = crop_gameplay_from_image(raw_frame, preset, ref_dir / "frame_gameplay.jpg")
        else:
            # demo frame
            demo_jpg = FRAMES_DIR / "valorant_demo_frame.jpg"
            if not demo_jpg.exists():
                demo_vid = ref_dir / "demo.mp4"
                generate_synthetic_valorant_clip(demo_vid, duration_sec=2.0)
                extract_thumbnail(demo_vid, demo_jpg, at_sec=0.8, width=1280)
            source_frame_record = str(demo_jpg)
            if include_facecam:
                gp_frame = demo_jpg
                fc_frame = crop_facecam_from_image(demo_jpg, preset, ref_dir / "demo_facecam.jpg")
            else:
                gp_frame = crop_gameplay_from_image(demo_jpg, preset, ref_dir / "demo_gameplay.jpg")

        out_name = f"studio_{body.aspect_ratio.replace(':', 'x')}_{int(time.time() * 1000)}.jpg"
        out_path = THUMBS_DIR / out_name
        interaction_id: str | None = None
        prompt_used = ""

        hook_text = body.hook_text.strip()
        badge_text = body.badge_text.strip()
        style_preset = body.style_preset
        flux_prompt = body.extra_instructions.strip()

        # Optional free Gemini 4 Hydrogen Art Director pass
        if body.auto_art_direct and settings.gemini_api_key:
            try:
                direction = art_direct_thumbnail_with_gemini(
                    gameplay_frame_path=gp_frame,
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_model,
                    language_style=settings.content_language_style,
                    existing_hook=hook_text,
                )
                hook_text = str(direction.get("hook_text") or hook_text)[:48]
                if not badge_text:
                    badge_text = str(direction.get("badge_text") or "")[:24]
                if direction.get("recommended_style") in STYLE_PRESETS:
                    style_preset = direction["recommended_style"]
                if not flux_prompt and direction.get("flux_backdrop_prompt"):
                    flux_prompt = str(direction["flux_backdrop_prompt"])
            except Exception:
                pass

        chosen_engine = (
            "pro_esports"
            if body.use_fallback_local
            else (settings.thumbnail_engine if body.engine_mode == "auto" else body.engine_mode)
        )
        has_cf = bool(settings.cloudflare_account_id and settings.cloudflare_api_token)
        if body.engine_mode == "auto" and chosen_engine == "pro_esports" and has_cf:
            chosen_engine = "cloudflare_flux"

        if chosen_engine == "gemini_nano_banana" and settings.gemini_api_key:
            try:
                _saved, interaction_id, prompt_used = generate_ai_thumbnail(
                    gameplay_frame_path=gp_frame,
                    facecam_frame_path=fc_frame,
                    output_path=out_path,
                    hook_text=hook_text,
                    aspect_ratio=body.aspect_ratio,
                    style_preset=style_preset,
                    language_style=settings.content_language_style,
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_image_model,
                    extra_instructions=body.extra_instructions,
                )
            except Exception as ai_exc:
                err_str = str(ai_exc)
                if "429" in err_str or "too_many_requests" in err_str or "limit: 0" in err_str:
                    _saved, eng = compose_pro_esports_thumbnail(
                        gameplay_frame_path=gp_frame,
                        facecam_frame_path=fc_frame,
                        output_path=out_path,
                        hook_text=hook_text,
                        aspect_ratio=body.aspect_ratio,
                        style_preset=style_preset,
                        badge_text=badge_text,
                        include_facecam=include_facecam,
                        use_ai_cutout=body.use_ai_cutout,
                        cloudflare_account_id=settings.cloudflare_account_id,
                        cloudflare_api_token=settings.cloudflare_api_token,
                        use_cloudflare_flux_backdrop=has_cf,
                        flux_prompt_override=flux_prompt,
                    )
                    prompt_used = f"[{eng} • Auto Fallback from Gemini Free Tier] {hook_text}"
                else:
                    raise
        else:
            _saved, eng = compose_pro_esports_thumbnail(
                gameplay_frame_path=gp_frame,
                facecam_frame_path=fc_frame,
                output_path=out_path,
                hook_text=hook_text,
                aspect_ratio=body.aspect_ratio,
                style_preset=style_preset,
                badge_text=badge_text,
                include_facecam=include_facecam,
                use_ai_cutout=body.use_ai_cutout,
                cloudflare_account_id=settings.cloudflare_account_id,
                cloudflare_api_token=settings.cloudflare_api_token,
                use_cloudflare_flux_backdrop=(chosen_engine == "cloudflare_flux" and has_cf),
                flux_prompt_override=flux_prompt,
            )
            prompt_used = f"[{eng}] {hook_text}"

        rec = ctx.db.create_thumbnail(
            clip_id=body.clip_id,
            aspect_ratio=body.aspect_ratio,
            style_preset=style_preset,
            hook_text=hook_text,
            prompt_used=prompt_used,
            source_frame_path=source_frame_record,
            output_path=str(out_path),
            interaction_id=interaction_id,
        )
        return rec.model_dump()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        shutil.rmtree(ref_dir, ignore_errors=True)


@router.post("/upload-cover")
async def upload_studio_9x16_cover(
    request: Request,
    file: UploadFile = File(...),
    fit_mode: str = Query(default="cover"),
    clip_id: int | None = Query(default=None),
    hook_text: str = Query(default="Custom 9:16 Cover"),
) -> dict[str, Any]:
    """Upload a custom 9:16 cover into the Thumbnail Studio gallery (and optionally apply to a clip)."""
    ctx = _ctx(request)
    orig_name = Path(file.filename or "cover.jpg").name
    ext = Path(orig_name).suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(
            status_code=400,
            detail="Unsupported image format. Upload a .png, .jpg, .jpeg, or .webp image.",
        )

    raw_bytes = await file.read()
    mode = "contain_blur" if fit_mode == "contain_blur" else "cover"
    out_name = f"studio_9x16_custom_{int(time.time() * 1000)}.jpg"
    out_path = THUMBS_DIR / out_name
    try:
        save_uploaded_9x16_cover(raw_bytes, out_path, fit_mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    label = hook_text.strip() or Path(orig_name).stem[:48] or "Custom 9:16 Cover"
    rec = ctx.db.create_thumbnail(
        clip_id=clip_id,
        aspect_ratio="9:16",
        style_preset="custom_upload",
        hook_text=label,
        prompt_used=f"[Custom Upload • {mode}] {orig_name}",
        source_frame_path=orig_name,
        output_path=str(out_path),
        interaction_id=None,
    )

    if clip_id is not None:
        clip = ctx.db.get_clip(clip_id)
        if clip:
            dest = THUMBS_DIR / f"clip_{clip_id}_ai_cover.jpg"
            shutil.copy2(out_path, dest)
            updated_clip = ctx.db.update_clip(
                clip_id,
                ai_cover_path=str(dest),
                cover_interaction_id=None,
                use_ai_cover=True,
            )
            if updated_clip:
                ctx.hub.publish_sync("clip_updated", updated_clip.model_dump())

    return rec.model_dump()


@router.post("/{thumb_id}/refine")
def refine_studio_thumbnail(
    thumb_id: int,
    body: ThumbnailRefineRequest,
    request: Request,
) -> dict[str, Any]:
    ctx = _ctx(request)
    rec = ctx.db.get_thumbnail(thumb_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    if not rec.interaction_id:
        raise HTTPException(
            status_code=400,
            detail="Conversational refinement requires a Gemini-generated thumbnail.",
        )

    settings = ctx.db.get_effective_settings()
    out_path = Path(rec.output_path)
    try:
        _saved, new_int_id = refine_ai_thumbnail(
            previous_interaction_id=rec.interaction_id,
            instruction=body.instruction,
            output_path=out_path,
            aspect_ratio=rec.aspect_ratio,
            api_key=settings.gemini_api_key,
            model=settings.gemini_image_model,
        )
        updated = ctx.db.update_thumbnail(
            thumb_id,
            interaction_id=new_int_id,
            prompt_used=f"{rec.prompt_used}\n[Refine] {body.instruction}",
        )
        assert updated is not None
        return updated.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{thumb_id}/image")
def serve_studio_thumbnail(thumb_id: int, request: Request):
    rec = _ctx(request).db.get_thumbnail(thumb_id)
    if not rec or not Path(rec.output_path).exists():
        raise HTTPException(status_code=404, detail="Thumbnail image file not found")
    return FileResponse(
        rec.output_path,
        media_type="image/jpeg",
        filename=f"clipforge_thumb_{thumb_id}_{rec.aspect_ratio.replace(':', 'x')}.jpg",
    )


@router.post("/{thumb_id}/apply/{clip_id}")
def apply_thumbnail_to_clip(thumb_id: int, clip_id: int, request: Request) -> dict[str, Any]:
    """Copy a generated thumbnail into a clip's 9:16 cover slot and enable auto-attach."""
    ctx = _ctx(request)
    rec = ctx.db.get_thumbnail(thumb_id)
    if not rec or not Path(rec.output_path).exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    dest = THUMBS_DIR / f"clip_{clip_id}_ai_cover.jpg"
    THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(rec.output_path, dest)
    updated = ctx.db.update_clip(
        clip_id,
        ai_cover_path=str(dest),
        thumbnail_hook=rec.hook_text or clip.thumbnail_hook,
        cover_interaction_id=rec.interaction_id,
        use_ai_cover=True,
    )
    assert updated is not None
    ctx.hub.publish_sync("clip_updated", updated.model_dump())
    return updated.model_dump()


@router.delete("/{thumb_id}")
def delete_studio_thumbnail(thumb_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    rec = ctx.db.get_thumbnail(thumb_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    Path(rec.output_path).unlink(missing_ok=True)
    ctx.db.delete_thumbnail(thumb_id)
    return {"deleted": True, "id": thumb_id}
