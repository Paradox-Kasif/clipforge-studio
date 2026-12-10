"""Local storage inspection & cleanup endpoints for clips, OBS replay buffers, and temp caches."""

from __future__ import annotations

import logging
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..config import (
    CAPTIONS_DIR,
    FRAMES_DIR,
    RAW_CLIPS_DIR,
    RENDERED_CLIPS_DIR,
    TEMP_DIR,
    THUMBS_DIR,
)
from ..models import ClipRecord
from ..state import AppContext

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/storage", tags=["storage"])

VIDEO_EXTS = {".mkv", ".mp4", ".flv", ".mov", ".ts", ".webm"}


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def _mb(byte_count: int) -> float:
    return round(byte_count / (1024.0 * 1024.0), 2)


def _dir_stats(directory: Path) -> tuple[int, int]:
    if not directory.exists():
        return 0, 0
    count = 0
    total = 0
    for p in directory.rglob("*"):
        if p.is_file():
            count += 1
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return count, total


def _resolve_replay_dir(ctx: AppContext) -> Path | None:
    settings = ctx.db.get_effective_settings()
    candidates: list[str] = []
    if settings.obs_replay_dir.strip():
        candidates.append(settings.obs_replay_dir.strip())
    obs_rec = ctx.coordinator.obs.get_status().get("record_directory")
    if obs_rec:
        candidates.append(str(obs_rec))
    default_videos = Path.home() / "Videos"
    if default_videos.is_dir():
        candidates.append(str(default_videos))

    for c in candidates:
        p = Path(c)
        if p.is_dir():
            return p.resolve()
    return None


def _is_published(clip: ClipRecord) -> bool:
    return (
        clip.status == "published"
        or clip.youtube_status == "published"
        or clip.instagram_status == "published"
    )


def _safe_unlink(path: Path) -> int:
    try:
        if path.is_file():
            sz = path.stat().st_size
            path.unlink(missing_ok=True)
            return sz
    except OSError as exc:
        logger.warning("Could not delete %s: %s", path, exc)
    return 0


def _find_orphan_files(ctx: AppContext) -> list[Path]:
    clips = ctx.db.list_clips(limit=5000)
    thumbs = ctx.db.list_thumbnails(limit=2000)

    referenced: set[Path] = set()
    for c in clips:
        for s in (c.raw_path, c.rendered_path, c.thumbnail_path, c.ai_cover_path):
            if s:
                try:
                    referenced.add(Path(s).resolve())
                except OSError:
                    pass
        referenced.add((CAPTIONS_DIR / f"clip_{c.id}.ass").resolve())
    for t in thumbs:
        for s in (t.output_path, t.source_frame_path):
            if s:
                try:
                    referenced.add(Path(s).resolve())
                except OSError:
                    pass

    orphans: list[Path] = []
    for folder in (RAW_CLIPS_DIR, RENDERED_CLIPS_DIR, CAPTIONS_DIR, THUMBS_DIR, FRAMES_DIR):
        if not folder.is_dir():
            continue
        for p in folder.iterdir():
            if p.is_file():
                try:
                    if p.resolve() not in referenced:
                        orphans.append(p)
                except OSError:
                    pass
    return orphans


class PublishedCleanupBody(BaseModel):
    mode: Literal["media_only", "delete_records"] = "media_only"
    include_external_raw: bool = True


class RawCleanupBody(BaseModel):
    clip_ids: list[int] | None = None
    include_external_raw: bool = True


class DeleteReplaysBody(BaseModel):
    filenames: list[str] = Field(default_factory=list)


class DisposeClipBody(BaseModel):
    target: Literal["raw", "edited", "both", "record"] = "raw"


@router.get("/summary")
def get_storage_summary(request: Request) -> dict[str, Any]:
    """Return full disk usage breakdown for clips, OBS replay buffer files, temp, and orphans."""
    ctx = _ctx(request)
    clips = ctx.db.list_clips(limit=1000)

    raw_cnt, raw_bytes = _dir_stats(RAW_CLIPS_DIR)
    rend_cnt, rend_bytes = _dir_stats(RENDERED_CLIPS_DIR)
    temp_cnt, temp_bytes = _dir_stats(TEMP_DIR)
    thumb_cnt, thumb_bytes = _dir_stats(THUMBS_DIR)
    cap_cnt, cap_bytes = _dir_stats(CAPTIONS_DIR)
    frame_cnt, frame_bytes = _dir_stats(FRAMES_DIR)

    orphans = _find_orphan_files(ctx)
    orphan_bytes = sum((p.stat().st_size for p in orphans if p.exists()), 0)

    # Map resolved raw_path -> clip IDs using it
    raw_ref_map: dict[Path, list[int]] = {}
    for c in clips:
        if c.raw_path:
            try:
                rp = Path(c.raw_path).resolve()
                raw_ref_map.setdefault(rp, []).append(c.id)
            except OSError:
                pass

    # Published & reclaimable stats
    pub_count = 0
    pub_bytes = 0
    reclaim_raw_count = 0
    reclaim_raw_bytes = 0
    seen_reclaim_paths: set[Path] = set()
    clips_media: list[dict[str, Any]] = []

    raw_root_resolved = RAW_CLIPS_DIR.resolve()
    for c in clips:
        raw_p = Path(c.raw_path) if c.raw_path else None
        raw_exists = bool(raw_p and raw_p.is_file())
        raw_sz = raw_p.stat().st_size if raw_exists and raw_p else 0
        raw_managed = False
        if raw_p and raw_exists:
            try:
                raw_managed = raw_root_resolved in raw_p.resolve().parents
            except OSError:
                raw_managed = False

        ed_p = Path(c.rendered_path) if c.rendered_path else None
        ed_exists = bool(ed_p and ed_p.is_file())
        ed_sz = ed_p.stat().st_size if ed_exists and ed_p else 0

        published = _is_published(c)
        if published:
            pub_count += 1
            pub_bytes += raw_sz + ed_sz

        if ed_exists and raw_exists and raw_p is not None:
            rp_res = raw_p.resolve()
            if rp_res not in seen_reclaim_paths:
                seen_reclaim_paths.add(rp_res)
                reclaim_raw_count += 1
                reclaim_raw_bytes += raw_sz

        clips_media.append(
            {
                "id": c.id,
                "title": c.title or f"Clip #{c.id}",
                "status": c.status,
                "published": published,
                "raw_exists": raw_exists,
                "raw_mb": _mb(raw_sz),
                "raw_name": raw_p.name if raw_p else "",
                "raw_managed": raw_managed,
                "edited_exists": ed_exists,
                "edited_mb": _mb(ed_sz),
                "created_at": c.created_at,
            }
        )

    # OBS Replay Buffer folder listing
    replay_dir = _resolve_replay_dir(ctx)
    replays: list[dict[str, Any]] = []
    replay_total_bytes = 0
    replay_unused_count = 0
    replay_unused_bytes = 0
    now_ts = time.time()

    if replay_dir and replay_dir.is_dir():
        video_files = sorted(
            (p for p in replay_dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for vf in video_files[:200]:
            try:
                st = vf.stat()
                vf_res = vf.resolve()
            except OSError:
                continue
            in_use_ids = raw_ref_map.get(vf_res, [])
            replay_total_bytes += st.st_size
            if not in_use_ids:
                replay_unused_count += 1
                replay_unused_bytes += st.st_size
            replays.append(
                {
                    "name": vf.name,
                    "size_mb": _mb(st.st_size),
                    "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                    "age_hours": round(max(0.0, (now_ts - st.st_mtime) / 3600.0), 1),
                    "in_use_by_clip_ids": in_use_ids,
                }
            )

    total_managed_bytes = raw_bytes + rend_bytes + temp_bytes + thumb_bytes + cap_bytes + frame_bytes

    return {
        "total_managed_mb": _mb(total_managed_bytes),
        "categories": {
            "raw_clips": {"files": raw_cnt, "size_mb": _mb(raw_bytes)},
            "rendered_clips": {"files": rend_cnt, "size_mb": _mb(rend_bytes)},
            "temp_cache": {"files": temp_cnt, "size_mb": _mb(temp_bytes)},
            "thumbs_and_meta": {
                "files": thumb_cnt + cap_cnt + frame_cnt,
                "size_mb": _mb(thumb_bytes + cap_bytes + frame_bytes),
            },
            "orphans": {"files": len(orphans), "size_mb": _mb(orphan_bytes)},
        },
        "published_clips": {
            "count": pub_count,
            "size_mb": _mb(pub_bytes),
        },
        "reclaimable_raw": {
            "count": reclaim_raw_count,
            "size_mb": _mb(reclaim_raw_bytes),
        },
        "replay_dir": {
            "path": str(replay_dir) if replay_dir else "",
            "exists": bool(replay_dir and replay_dir.is_dir()),
            "total_files": len(replays),
            "total_mb": _mb(replay_total_bytes),
            "unused_files": replay_unused_count,
            "unused_mb": _mb(replay_unused_bytes),
        },
        "replays": replays,
        "clips_media": clips_media,
    }


@router.post("/cleanup/temp")
def cleanup_temp_cache() -> dict[str, Any]:
    """Delete all temporary proxies, trimmed download cache, and downloaded VOD files."""
    files_cnt, bytes_before = _dir_stats(TEMP_DIR)
    if TEMP_DIR.exists():
        for child in list(TEMP_DIR.iterdir()):
            try:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
            except OSError:
                pass
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    _, bytes_after = _dir_stats(TEMP_DIR)
    freed = max(0, bytes_before - bytes_after)
    return {"deleted_files": files_cnt, "freed_mb": _mb(freed)}


@router.post("/cleanup/orphans")
def cleanup_orphan_files(request: Request) -> dict[str, Any]:
    """Delete unreferenced orphan media files in ClipForge's managed data folders."""
    orphans = _find_orphan_files(_ctx(request))
    deleted = 0
    freed = 0
    for p in orphans:
        sz = _safe_unlink(p)
        if sz > 0 or not p.exists():
            deleted += 1
            freed += sz
    return {"deleted_files": deleted, "freed_mb": _mb(freed)}


@router.post("/cleanup/published")
def cleanup_published_clips(body: PublishedCleanupBody, request: Request) -> dict[str, Any]:
    """Dispose heavy video files (or full clip records) for already-published clips."""
    ctx = _ctx(request)
    all_clips = ctx.db.list_clips(limit=2000)
    published_clips = [c for c in all_clips if _is_published(c)]
    published_ids = {c.id for c in published_clips}

    # Protect raw files still referenced by unpublished clips
    protected_raws: set[Path] = set()
    for c in all_clips:
        if c.id not in published_ids and c.raw_path:
            try:
                protected_raws.add(Path(c.raw_path).resolve())
            except OSError:
                pass

    raw_root = RAW_CLIPS_DIR.resolve()
    freed = 0
    deleted_files = 0
    affected_clips = 0

    for c in published_clips:
        affected_clips += 1
        if c.rendered_path:
            rp = Path(c.rendered_path)
            sz = _safe_unlink(rp)
            if sz:
                freed += sz
                deleted_files += 1

        if c.raw_path:
            raw_p = Path(c.raw_path)
            try:
                raw_res = raw_p.resolve()
            except OSError:
                raw_res = None
            is_managed = bool(raw_res and raw_root in raw_res.parents)
            if raw_res and raw_res not in protected_raws and (is_managed or body.include_external_raw):
                sz = _safe_unlink(raw_p)
                if sz:
                    freed += sz
                    deleted_files += 1

        if body.mode == "delete_records":
            for extra in (c.thumbnail_path, c.ai_cover_path):
                if extra:
                    sz = _safe_unlink(Path(extra))
                    if sz:
                        freed += sz
                        deleted_files += 1
            cap_p = CAPTIONS_DIR / f"clip_{c.id}.ass"
            sz = _safe_unlink(cap_p)
            if sz:
                freed += sz
                deleted_files += 1
            ctx.db.delete_clip(c.id)
            ctx.hub.publish_sync("clip_deleted", {"id": c.id})
        else:
            updated = ctx.db.update_clip(c.id, rendered_path=None)
            if updated:
                ctx.hub.publish_sync("clip_updated", updated.model_dump())

    return {
        "affected_clips": affected_clips,
        "deleted_files": deleted_files,
        "freed_mb": _mb(freed),
        "mode": body.mode,
    }


@router.post("/cleanup/raw-keep-edited")
def cleanup_raw_keep_edited(body: RawCleanupBody, request: Request) -> dict[str, Any]:
    """Delete large original raw replays for clips that already have an edited 9:16 MP4."""
    ctx = _ctx(request)
    all_clips = ctx.db.list_clips(limit=2000)
    target_set = set(body.clip_ids) if body.clip_ids else None

    targets = [
        c
        for c in all_clips
        if (target_set is None or c.id in target_set)
        and c.rendered_path
        and Path(c.rendered_path).is_file()
        and c.raw_path
        and Path(c.raw_path).is_file()
    ]
    target_ids = {c.id for c in targets}

    # Never delete a raw file still needed by another clip without a rendered 9:16 video
    protected_raws: set[Path] = set()
    for c in all_clips:
        if c.id not in target_ids and c.raw_path:
            if not (c.rendered_path and Path(c.rendered_path).is_file()):
                try:
                    protected_raws.add(Path(c.raw_path).resolve())
                except OSError:
                    pass

    raw_root = RAW_CLIPS_DIR.resolve()
    freed = 0
    deleted_files = 0
    for c in targets:
        raw_p = Path(c.raw_path)
        try:
            raw_res = raw_p.resolve()
        except OSError:
            continue
        is_managed = raw_root in raw_res.parents
        if raw_res in protected_raws:
            continue
        if is_managed or body.include_external_raw:
            sz = _safe_unlink(raw_p)
            if sz:
                freed += sz
                deleted_files += 1

    return {"deleted_files": deleted_files, "freed_mb": _mb(freed)}


@router.post("/replays/delete")
def delete_obs_replay_files(body: DeleteReplaysBody, request: Request) -> dict[str, Any]:
    """Safely delete selected video files strictly inside the configured OBS Replay directory."""
    ctx = _ctx(request)
    replay_dir = _resolve_replay_dir(ctx)
    if not replay_dir or not replay_dir.is_dir():
        raise HTTPException(status_code=400, detail="OBS Replay Buffer directory is not configured or missing.")

    deleted = 0
    freed = 0
    skipped: list[str] = []

    for raw_name in body.filenames:
        name = Path(raw_name).name
        if not name or name != raw_name or Path(name).suffix.lower() not in VIDEO_EXTS:
            skipped.append(raw_name)
            continue
        candidate = (replay_dir / name).resolve()
        if candidate.parent != replay_dir:
            skipped.append(raw_name)
            continue
        sz = _safe_unlink(candidate)
        if sz > 0 or not candidate.exists():
            deleted += 1
            freed += sz
        else:
            skipped.append(raw_name)

    return {"deleted_files": deleted, "freed_mb": _mb(freed), "skipped": skipped}


@router.post("/clips/{clip_id}/dispose")
def dispose_single_clip_media(clip_id: int, body: DisposeClipBody, request: Request) -> dict[str, Any]:
    """Dispose raw file, edited 9:16 file, both, or full record for a single clip."""
    ctx = _ctx(request)
    clip = ctx.db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    freed = 0
    deleted_files = 0

    if body.target in {"raw", "both", "record"} and clip.raw_path:
        sz = _safe_unlink(Path(clip.raw_path))
        if sz:
            freed += sz
            deleted_files += 1

    if body.target in {"edited", "both", "record"} and clip.rendered_path:
        sz = _safe_unlink(Path(clip.rendered_path))
        if sz:
            freed += sz
            deleted_files += 1

    if body.target == "record":
        for extra in (clip.thumbnail_path, clip.ai_cover_path):
            if extra:
                freed += _safe_unlink(Path(extra))
        freed += _safe_unlink(CAPTIONS_DIR / f"clip_{clip_id}.ass")
        ctx.db.delete_clip(clip_id)
        ctx.hub.publish_sync("clip_deleted", {"id": clip_id})
    elif body.target in {"edited", "both"}:
        updated = ctx.db.update_clip(clip_id, rendered_path=None)
        if updated:
            ctx.hub.publish_sync("clip_updated", updated.model_dump())

    return {"clip_id": clip_id, "target": body.target, "deleted_files": deleted_files, "freed_mb": _mb(freed)}
