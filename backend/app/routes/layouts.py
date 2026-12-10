"""Layout Preset CRUD & live 16:9 frame capture endpoints for the Visual Crop Designer."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from ..config import FRAMES_DIR, TEMP_DIR
from ..models import LayoutPresetCreate, LayoutPresetUpdate
from ..pipeline.renderer import extract_thumbnail, generate_synthetic_valorant_clip
from ..state import AppContext

router = APIRouter(prefix="/api/layouts", tags=["layouts"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("")
def list_presets(request: Request) -> list[dict[str, Any]]:
    return [p.model_dump() for p in _ctx(request).db.list_presets()]


@router.post("")
def create_preset(body: LayoutPresetCreate, request: Request) -> dict[str, Any]:
    return _ctx(request).db.create_preset(body).model_dump()


@router.patch("/{preset_id}")
def update_preset(preset_id: int, body: LayoutPresetUpdate, request: Request) -> dict[str, Any]:
    updated = _ctx(request).db.update_preset(preset_id, body)
    if not updated:
        raise HTTPException(status_code=404, detail="Preset not found")
    return updated.model_dump()


@router.delete("/{preset_id}")
def delete_preset(preset_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    if len(ctx.db.list_presets()) <= 1:
        raise HTTPException(status_code=400, detail="Cannot delete the last remaining layout preset")
    if not ctx.db.delete_preset(preset_id):
        raise HTTPException(status_code=404, detail="Preset not found")
    return {"deleted": True, "id": preset_id}


@router.post("/capture-obs-frame")
def capture_obs_frame(request: Request) -> dict[str, str]:
    ctx = _ctx(request)
    try:
        frame_path = ctx.coordinator.obs.capture_live_frame()
        return {
            "filename": frame_path.name,
            "url": f"/api/layouts/frame/{frame_path.name}?t={int(time.time() * 1000)}",
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/generate-demo-frame")
def generate_demo_frame() -> dict[str, str]:
    """Create a 1920x1080 Valorant demo frame showing Facecam, Gameplay & Killfeed zones."""
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    demo_vid = TEMP_DIR / "layout_demo_source.mp4"
    demo_jpg = FRAMES_DIR / "valorant_demo_frame.jpg"
    if not demo_jpg.exists():
        generate_synthetic_valorant_clip(demo_vid, duration_sec=2.0)
        extract_thumbnail(demo_vid, demo_jpg, at_sec=0.8, width=1280)
        demo_vid.unlink(missing_ok=True)
    return {
        "filename": demo_jpg.name,
        "url": f"/api/layouts/frame/{demo_jpg.name}?t={int(time.time() * 1000)}",
    }


@router.post("/upload-frame")
async def upload_reference_frame(file: UploadFile = File(...)) -> dict[str, str]:
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "frame.jpg").suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".webp"}:
        out_name = f"custom_frame_{int(time.time())}{suffix}"
        dest = FRAMES_DIR / out_name
        with dest.open("wb") as out:
            shutil.copyfileobj(file.file, out)
        return {"filename": out_name, "url": f"/api/layouts/frame/{out_name}"}

    if suffix in {".mp4", ".mkv", ".mov", ".webm"}:
        tmp_vid = TEMP_DIR / f"frame_src_{int(time.time())}{suffix}"
        with tmp_vid.open("wb") as out:
            shutil.copyfileobj(file.file, out)
        out_name = f"video_frame_{int(time.time())}.jpg"
        dest = FRAMES_DIR / out_name
        try:
            extract_thumbnail(tmp_vid, dest, at_sec=1.0, width=1280)
        finally:
            tmp_vid.unlink(missing_ok=True)
        return {"filename": out_name, "url": f"/api/layouts/frame/{out_name}"}

    raise HTTPException(status_code=400, detail="Upload an image (JPG/PNG/WebP) or video (MP4/MKV).")


@router.get("/frame/{filename}")
def serve_reference_frame(filename: str):
    safe = Path(filename).name
    path = FRAMES_DIR / safe
    if not path.exists():
        raise HTTPException(status_code=404, detail="Frame not found")
    media_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media_type)
