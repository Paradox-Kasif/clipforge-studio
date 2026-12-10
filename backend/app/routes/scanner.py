"""VOD & Local Recording Hype Scanner endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from ..models import VodScanRequest
from ..state import AppContext

router = APIRouter(prefix="/api/scanner", tags=["scanner"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("/jobs")
def list_scan_jobs(request: Request) -> list[dict[str, Any]]:
    return [j.model_dump() for j in _ctx(request).db.list_scan_jobs()]


@router.get("/recordings")
def list_recent_recordings(request: Request) -> list[dict[str, Any]]:
    """Return recent local OBS recording files (.mkv/.mp4/.mov) for 1-tap scanning."""
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    obs_dir = ctx.coordinator.obs.get_status().get("record_directory") or ""
    candidate_dirs = [
        d for d in (obs_dir, settings.obs_replay_dir, str(Path.home() / "Videos")) if d
    ]
    seen_paths: set[str] = set()
    files: list[Path] = []
    for raw_dir in candidate_dirs:
        p = Path(raw_dir)
        if not p.exists() or not p.is_dir():
            continue
        try:
            for item in p.iterdir():
                if (
                    item.is_file()
                    and item.suffix.lower() in {".mkv", ".mp4", ".mov", ".flv"}
                    and str(item.resolve()) not in seen_paths
                ):
                    seen_paths.add(str(item.resolve()))
                    files.append(item)
        except OSError:
            continue

    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    results: list[dict[str, Any]] = []
    for f in files[:20]:
        st = f.stat()
        results.append(
            {
                "name": f.name,
                "path": str(f.resolve()),
                "size_mb": round(st.st_size / (1024 * 1024), 1),
                "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return results


@router.delete("/jobs/{job_id}")
def delete_scan_job(job_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    if not ctx.db.delete_scan_job(job_id):
        raise HTTPException(status_code=404, detail="Scan job not found")
    return {"deleted": True, "id": job_id}


@router.post("/start")
def start_vod_scan(body: VodScanRequest, request: Request) -> dict[str, Any]:
    job = _ctx(request).scanner.start_scan(body)
    return job.model_dump()


@router.get("/jobs/{job_id}")
def get_scan_job(job_id: int, request: Request) -> dict[str, Any]:
    job = _ctx(request).db.get_scan_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Scan job not found")
    return job.model_dump()


@router.post("/jobs/{job_id}/extract/{candidate_index}")
def extract_candidate(
    job_id: int,
    candidate_index: int,
    request: Request,
    layout_preset_id: int | None = Query(default=None),
) -> dict[str, Any]:
    try:
        clip = _ctx(request).scanner.extract_candidate_to_clip(
            job_id=job_id,
            candidate_index=candidate_index,
            layout_preset_id=layout_preset_id,
        )
        return clip.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
