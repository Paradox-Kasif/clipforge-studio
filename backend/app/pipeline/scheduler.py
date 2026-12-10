"""Smart Peak-Time Drip Scheduler for YouTube Shorts (native publishAt) & Instagram Reels."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..config import Settings
from ..db import Database
from ..models import AutoScheduleAllRequest, ScheduleClipRequest, ScheduledPostRecord
from ..publishers.discord_webhook import send_discord_clip_drop
from ..publishers.instagram_reels import publish_instagram_reel
from ..publishers.media_stager import MediaStager
from ..publishers.youtube_shorts import upload_youtube_short
from ..ws_manager import EventHub

logger = logging.getLogger(__name__)

_FALLBACK_OFFSETS = {
    "asia/kolkata": timezone(timedelta(hours=5, minutes=30)),
    "ist": timezone(timedelta(hours=5, minutes=30)),
    "utc": timezone.utc,
    "america/new_york": timezone(timedelta(hours=-5)),
    "america/los_angeles": timezone(timedelta(hours=-8)),
    "europe/london": timezone.utc,
    "asia/singapore": timezone(timedelta(hours=8)),
}


def resolve_timezone(tz_name: str):
    """Resolve IANA timezone with clean fallback on Windows without tzdata."""
    clean = (tz_name or "Asia/Kolkata").strip()
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(clean)
    except Exception:
        return _FALLBACK_OFFSETS.get(clean.lower(), timezone(timedelta(hours=5, minutes=30)))


def parse_peak_slots(slots_csv: str) -> list[tuple[int, int]]:
    """Parse comma-separated HH:MM peak gaming slots (e.g. '12:30,18:30,21:30')."""
    parsed: list[tuple[int, int]] = []
    for raw in (slots_csv or "12:30,18:30,21:30").split(","):
        tok = raw.strip()
        if ":" not in tok:
            continue
        try:
            hh, mm = tok.split(":", 1)
            h_i, m_i = int(hh), int(mm)
            if 0 <= h_i <= 23 and 0 <= m_i <= 59:
                parsed.append((h_i, m_i))
        except ValueError:
            continue
    if not parsed:
        parsed = [(12, 30), (18, 30), (21, 30)]
    return sorted(set(parsed))


def compute_next_peak_slot(
    db: Database,
    settings: Settings,
    platform: str,
    *,
    now_utc: datetime | None = None,
) -> tuple[datetime, datetime]:
    """
    Find the next open peak gaming slot (at least 20 mins in the future and respecting
    scheduler_min_gap_hours from any existing scheduled post on that platform).
    Returns (slot_utc, slot_local).
    """
    tz = resolve_timezone(settings.scheduler_timezone)
    slots = parse_peak_slots(settings.scheduler_peak_slots)
    min_gap = timedelta(hours=max(1, int(settings.scheduler_min_gap_hours)))

    now = now_utc or datetime.now(timezone.utc)
    earliest = now + timedelta(minutes=20)
    now_local = earliest.astimezone(tz)

    existing_posts = db.list_scheduled_posts(status="scheduled", platform=platform, limit=200)
    occupied_utcs: list[datetime] = []
    for p in existing_posts:
        try:
            occupied_utcs.append(datetime.fromisoformat(p.scheduled_for_utc.replace("Z", "+00:00")))
        except ValueError:
            pass

    for day_offset in range(0, 30):
        day = now_local.date() + timedelta(days=day_offset)
        for hh, mm in slots:
            cand_local = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            cand_utc = cand_local.astimezone(timezone.utc)
            if cand_utc < earliest:
                continue
            if any(abs(cand_utc - occ) < min_gap for occ in occupied_utcs):
                continue
            return cand_utc, cand_local

    # Fallback if 30 days packed
    fb_utc = earliest + timedelta(hours=4)
    return fb_utc, fb_utc.astimezone(tz)


class DripSchedulerService:
    """Manages peak-time clip scheduling and runs a lightweight background drip publisher."""

    def __init__(self, *, db: Database, hub: EventHub, stager: MediaStager) -> None:
        self.db = db
        self.hub = hub
        self.stager = stager
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="clipforge-drip-scheduler",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.process_due_posts()
            except Exception as exc:
                logger.warning("Drip scheduler tick error: %s", exc)
            self._stop_event.wait(timeout=30.0)

    def schedule_clip(self, req: ScheduleClipRequest) -> list[ScheduledPostRecord]:
        clip = self.db.get_clip(req.clip_id)
        if not clip:
            raise ValueError(f"Clip #{req.clip_id} not found")
        if not clip.rendered_path or not Path(clip.rendered_path).exists():
            raise ValueError(f"Clip #{req.clip_id} is not rendered yet")

        settings = self.db.get_effective_settings()
        tz = resolve_timezone(settings.scheduler_timezone)
        created: list[ScheduledPostRecord] = []

        for platform in req.platforms:
            if req.scheduled_for_iso:
                dt = datetime.fromisoformat(req.scheduled_for_iso.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=tz)
                slot_utc = dt.astimezone(timezone.utc)
                slot_local = dt.astimezone(tz)
            else:
                slot_utc, slot_local = compute_next_peak_slot(self.db, settings, platform)

            slot_utc_iso = slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            slot_local_str = slot_local.strftime("%Y-%m-%d %I:%M %p")

            use_native_yt = (
                platform == "youtube"
                and (
                    req.use_youtube_native
                    if req.use_youtube_native is not None
                    else settings.scheduler_use_youtube_native_publish_at
                )
            )

            yt_native_done = False
            pub_url: str | None = None

            if use_native_yt:
                cover_file = (
                    clip.ai_cover_path
                    if clip.use_ai_cover and clip.ai_cover_path and Path(clip.ai_cover_path).exists()
                    else None
                )
                res = upload_youtube_short(
                    video_path=clip.rendered_path,
                    title=clip.title,
                    description=clip.description,
                    hashtags=clip.hashtags,
                    privacy_status="private",
                    publish_at_iso=slot_utc_iso,
                    thumbnail_path=cover_file,
                )
                self.db.record_upload_quota("youtube")
                self.db.update_clip(
                    clip.id,
                    youtube_video_id=res["video_id"],
                    youtube_url=res["url"],
                    youtube_status=f"scheduled ({slot_local_str})",
                )
                yt_native_done = True
                pub_url = res["url"]

            post = self.db.create_scheduled_post(
                clip_id=clip.id,
                platform=platform,
                scheduled_for_utc=slot_utc_iso,
                scheduled_for_local=slot_local_str,
                timezone_name=settings.scheduler_timezone,
                privacy_status=req.privacy_status,
                status="scheduled",
                youtube_native_scheduled=yt_native_done,
                published_url=pub_url,
            )
            created.append(post)
            self.hub.publish_sync("schedule_updated", post.model_dump())

        return created

    def auto_schedule_all_ready(self, req: AutoScheduleAllRequest) -> list[ScheduledPostRecord]:
        """Auto-space all ready unpublished clips across upcoming peak gaming slots (highest Hype first)."""
        ready_clips = self.db.list_clips(status="ready", sort_by="hype", limit=req.max_clips * 2)
        existing_scheduled = self.db.list_scheduled_posts(status="scheduled", limit=200)
        already_queued = {(p.clip_id, p.platform) for p in existing_scheduled}

        scheduled_results: list[ScheduledPostRecord] = []
        clips_scheduled = 0

        for clip in ready_clips:
            if clips_scheduled >= req.max_clips:
                break
            target_platforms: list[str] = []
            for plat in req.platforms:
                if (clip.id, plat) in already_queued:
                    continue
                if plat == "youtube" and clip.youtube_status.startswith(("published", "scheduled")):
                    continue
                if plat == "instagram" and clip.instagram_status == "published":
                    continue
                target_platforms.append(plat)

            if not target_platforms:
                continue

            posts = self.schedule_clip(
                ScheduleClipRequest(
                    clip_id=clip.id,
                    platforms=target_platforms,  # type: ignore
                    privacy_status=req.privacy_status,
                )
            )
            scheduled_results.extend(posts)
            for p in posts:
                already_queued.add((p.clip_id, p.platform))
            clips_scheduled += 1

        return scheduled_results

    def process_due_posts(self, *, now_utc: datetime | None = None) -> list[ScheduledPostRecord]:
        """Check for due scheduled posts and publish them automatically."""
        now = now_utc or datetime.now(timezone.utc)
        due_posts = self.db.list_scheduled_posts(status="scheduled", limit=50)
        processed: list[ScheduledPostRecord] = []

        for post in due_posts:
            try:
                sched_dt = datetime.fromisoformat(post.scheduled_for_utc.replace("Z", "+00:00"))
            except ValueError:
                continue
            if sched_dt > now:
                continue

            if post.youtube_native_scheduled:
                # Already uploaded natively to YouTube with publishAt — mark published & fire Discord drop!
                updated = self.db.update_scheduled_post(post.id, status="published")
                clip = self.db.get_clip(post.clip_id)
                if clip:
                    self.db.update_clip(clip.id, youtube_status="published", status="published")
                    self._maybe_discord_drop(clip, youtube_url=post.published_url)
                if updated:
                    processed.append(updated)
                    self.hub.publish_sync("schedule_updated", updated.model_dump())
                continue

            updated = self.publish_scheduled_post_now(post.id)
            processed.append(updated)

        return processed

    def publish_scheduled_post_now(self, post_id: int) -> ScheduledPostRecord:
        """Immediately execute a scheduled post on its target platform + optional Discord Auto-Drop."""
        post = self.db.get_scheduled_post(post_id)
        if not post:
            raise ValueError(f"Scheduled post #{post_id} not found")
        clip = self.db.get_clip(post.clip_id)
        if not clip or not clip.rendered_path or not Path(clip.rendered_path).exists():
            failed = self.db.update_scheduled_post(
                post_id, status="failed", error_message="Rendered clip file missing"
            )
            assert failed is not None
            return failed

        settings = self.db.get_effective_settings()
        self.db.update_scheduled_post(post_id, status="publishing", error_message=None)
        cover_file = (
            clip.ai_cover_path
            if clip.use_ai_cover and clip.ai_cover_path and Path(clip.ai_cover_path).exists()
            else None
        )

        try:
            if post.platform == "youtube":
                res = upload_youtube_short(
                    video_path=clip.rendered_path,
                    title=clip.title,
                    description=clip.description,
                    hashtags=clip.hashtags,
                    privacy_status=post.privacy_status,
                    thumbnail_path=cover_file,
                )
                self.db.record_upload_quota("youtube")
                clip = self.db.update_clip(
                    clip.id,
                    youtube_video_id=res["video_id"],
                    youtube_url=res["url"],
                    youtube_status="published",
                    status="published",
                )
                updated = self.db.update_scheduled_post(
                    post_id, status="published", published_url=res["url"]
                )
                if clip:
                    self._maybe_discord_drop(clip, youtube_url=res["url"])
            else:
                res = publish_instagram_reel(
                    video_path=clip.rendered_path,
                    caption=f"{clip.title}\n\n{clip.description}".strip(),
                    hashtags=clip.hashtags,
                    settings=settings,
                    stager=self.stager,
                    cover_path=cover_file,
                )
                self.db.record_upload_quota("instagram")
                clip = self.db.update_clip(
                    clip.id,
                    instagram_media_id=res["media_id"],
                    instagram_url=res["url"],
                    instagram_status="published",
                    status="published",
                )
                updated = self.db.update_scheduled_post(
                    post_id, status="published", published_url=res["url"]
                )
                if clip:
                    self._maybe_discord_drop(clip, instagram_url=res["url"])

            assert updated is not None
            if clip:
                self.hub.publish_sync("clip_updated", clip.model_dump())
            self.hub.publish_sync("schedule_updated", updated.model_dump())
            return updated
        except Exception as exc:
            logger.warning("Scheduled publish #%d failed: %s", post_id, exc)
            failed = self.db.update_scheduled_post(
                post_id, status="failed", error_message=str(exc)
            )
            assert failed is not None
            self.hub.publish_sync("schedule_updated", failed.model_dump())
            return failed

    def _maybe_discord_drop(
        self,
        clip,
        *,
        youtube_url: str | None = None,
        instagram_url: str | None = None,
    ) -> None:
        settings = self.db.get_effective_settings()
        if not settings.discord_auto_drop_enabled or not settings.discord_webhook_url.strip():
            return
        try:
            send_discord_clip_drop(
                settings.discord_webhook_url,
                clip,
                youtube_url=youtube_url,
                instagram_url=instagram_url,
                role_ping=settings.discord_role_ping,
            )
        except Exception as exc:
            logger.warning("Discord auto-drop failed for clip #%d: %s", clip.id, exc)
