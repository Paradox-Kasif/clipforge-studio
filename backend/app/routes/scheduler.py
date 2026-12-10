"""Smart Peak-Time Drip Scheduler routes for YouTube Shorts & Instagram Reels."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from ..models import AutoScheduleAllRequest, ScheduleClipRequest
from ..pipeline.scheduler import compute_next_peak_slot
from ..state import AppContext

router = APIRouter(prefix="/api/scheduler", tags=["scheduler"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("")
def get_schedule(
    request: Request,
    status: str = Query(default="all"),
) -> dict[str, Any]:
    ctx = _ctx(request)
    settings = ctx.db.get_effective_settings()
    posts = ctx.db.list_scheduled_posts(status=status)

    next_slots: dict[str, dict[str, str]] = {}
    for plat in ("youtube", "instagram"):
        utc_dt, local_dt = compute_next_peak_slot(ctx.db, settings, plat)
        next_slots[plat] = {
            "utc": utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "local": local_dt.strftime("%Y-%m-%d %I:%M %p"),
        }

    return {
        "posts": [p.model_dump() for p in posts],
        "next_slots": next_slots,
        "config": {
            "timezone": settings.scheduler_timezone,
            "peak_slots": settings.scheduler_peak_slots,
            "min_gap_hours": settings.scheduler_min_gap_hours,
            "use_youtube_native": settings.scheduler_use_youtube_native_publish_at,
        },
    }


@router.post("/schedule")
def schedule_clip(body: ScheduleClipRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    try:
        posts = ctx.scheduler.schedule_clip(body)
        return {"scheduled": [p.model_dump() for p in posts], "count": len(posts)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/auto-schedule-all")
def auto_schedule_all(body: AutoScheduleAllRequest, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    try:
        posts = ctx.scheduler.auto_schedule_all_ready(body)
        return {"scheduled": [p.model_dump() for p in posts], "count": len(posts)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{post_id}/publish-now")
def publish_scheduled_now(post_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    try:
        updated = ctx.scheduler.publish_scheduled_post_now(post_id)
        return updated.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{post_id}")
def delete_scheduled_post(post_id: int, request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    existing = ctx.db.get_scheduled_post(post_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Scheduled post not found")
    ctx.db.delete_scheduled_post(post_id)
    ctx.hub.publish_sync("schedule_deleted", {"id": post_id})
    return {"deleted": True, "id": post_id}
