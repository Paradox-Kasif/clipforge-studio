"""SQLite persistence layer for ClipForge."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DB_PATH, Settings, ensure_data_dirs, load_env_settings
from .models import (
    CaptionSegment,
    CaptionStyle,
    ClipRecord,
    GeneratedThumbnailRecord,
    LayoutPreset,
    LayoutPresetCreate,
    LayoutPresetUpdate,
    NormalizedRect,
    ScanCandidate,
    ScanJobRecord,
    ScheduledPostRecord,
    VideoOverlayItem,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe SQLite repository for clips, layout presets, scan jobs, and settings."""

    def __init__(self, db_path: Path | None = None) -> None:
        ensure_data_dirs()
        self.db_path = db_path or DB_PATH
        self._lock = threading.RLock()
        self._init_schema()
        self._seed_default_presets()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS layout_presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    template_type TEXT NOT NULL DEFAULT 'split_stacked',
                    facecam_rect_json TEXT NOT NULL,
                    gameplay_rect_json TEXT NOT NULL,
                    killfeed_enabled INTEGER NOT NULL DEFAULT 1,
                    killfeed_rect_json TEXT,
                    facecam_ratio REAL NOT NULL DEFAULT 0.32,
                    pip_position TEXT NOT NULL DEFAULT 'top_center',
                    pip_scale REAL NOT NULL DEFAULT 0.34,
                    caption_style_json TEXT NOT NULL,
                    is_default INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS clips (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_source TEXT NOT NULL,
                    triggered_by TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    raw_path TEXT NOT NULL,
                    rendered_path TEXT,
                    thumbnail_path TEXT,
                    status TEXT NOT NULL DEFAULT 'captured',
                    progress INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    duration_sec REAL NOT NULL DEFAULT 0.0,
                    start_sec REAL NOT NULL DEFAULT 0.0,
                    end_sec REAL NOT NULL DEFAULT 0.0,
                    hype_score INTEGER NOT NULL DEFAULT 0,
                    event_type TEXT NOT NULL DEFAULT 'highlight',
                    valorant_tags_json TEXT NOT NULL DEFAULT '[]',
                    title TEXT NOT NULL DEFAULT '',
                    caption_hook TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    hashtags_json TEXT NOT NULL DEFAULT '[]',
                    captions_enabled INTEGER NOT NULL DEFAULT 1,
                    transcript_json TEXT NOT NULL DEFAULT '[]',
                    layout_preset_id INTEGER,
                    youtube_video_id TEXT,
                    youtube_status TEXT NOT NULL DEFAULT 'not_published',
                    youtube_url TEXT,
                    instagram_media_id TEXT,
                    instagram_status TEXT NOT NULL DEFAULT 'not_published',
                    instagram_url TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(layout_preset_id) REFERENCES layout_presets(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS scan_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_type TEXT NOT NULL,
                    source_path_or_url TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    progress INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    candidates_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS quota_usage (
                    date_utc TEXT PRIMARY KEY,
                    youtube_units INTEGER NOT NULL DEFAULT 0,
                    youtube_uploads INTEGER NOT NULL DEFAULT 0,
                    instagram_uploads INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS generated_thumbnails (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    clip_id INTEGER,
                    aspect_ratio TEXT NOT NULL DEFAULT '16:9',
                    style_preset TEXT NOT NULL DEFAULT 'esports_crimson',
                    hook_text TEXT NOT NULL DEFAULT '',
                    prompt_used TEXT NOT NULL DEFAULT '',
                    source_frame_path TEXT NOT NULL DEFAULT '',
                    output_path TEXT NOT NULL,
                    interaction_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(clip_id) REFERENCES clips(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS scheduled_posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    clip_id INTEGER NOT NULL,
                    platform TEXT NOT NULL,
                    scheduled_for_utc TEXT NOT NULL,
                    scheduled_for_local TEXT NOT NULL,
                    timezone_name TEXT NOT NULL DEFAULT 'Asia/Kolkata',
                    privacy_status TEXT NOT NULL DEFAULT 'public',
                    status TEXT NOT NULL DEFAULT 'scheduled',
                    youtube_native_scheduled INTEGER NOT NULL DEFAULT 0,
                    published_url TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(clip_id) REFERENCES clips(id) ON DELETE CASCADE
                );
                """
            )
            # Safe idempotent v2 migrations for existing v1 databases
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(clips)").fetchall()
            }
            v2_clip_cols = {
                "thumbnail_hook": "TEXT NOT NULL DEFAULT ''",
                "ai_cover_path": "TEXT",
                "cover_interaction_id": "TEXT",
                "use_ai_cover": "INTEGER NOT NULL DEFAULT 1",
                "peak_moment_sec": "REAL",
                "intro_effect_enabled": "INTEGER",
                "intro_effect_style": "TEXT",
                "outro_effect_style": "TEXT",
                "intro_sfx_enabled": "INTEGER",
                "intro_sfx_track": "TEXT",
                "outro_audio_enabled": "INTEGER",
                "outro_audio_track": "TEXT",
                "hook_banner_enabled": "INTEGER",
                "reaction_zoom_enabled": "INTEGER",
                "bgm_enabled": "INTEGER",
                "bgm_track": "TEXT",
                "meme_stickers_enabled": "INTEGER",
                "overlays_json": "TEXT NOT NULL DEFAULT '[]'",
            }
            for col_name, col_def in v2_clip_cols.items():
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE clips ADD COLUMN {col_name} {col_def}")

    def _seed_default_presets(self) -> None:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM layout_presets").fetchone()[0]
            if count > 0:
                return

        defaults = [
            LayoutPresetCreate(
                name="Valorant Split + Killfeed",
                template_type="split_stacked",
                facecam_rect=NormalizedRect(x=0.015, y=0.68, w=0.24, h=0.28),
                gameplay_rect=NormalizedRect(x=0.22, y=0.0, w=0.56, h=1.0),
                killfeed_enabled=True,
                killfeed_rect=NormalizedRect(x=0.74, y=0.04, w=0.25, h=0.22),
                facecam_ratio=0.32,
                is_default=True,
            ),
            LayoutPresetCreate(
                name="Fullscreen Action + Top PiP Cam",
                template_type="fullscreen_pip",
                facecam_rect=NormalizedRect(x=0.015, y=0.68, w=0.24, h=0.28),
                gameplay_rect=NormalizedRect(x=0.32, y=0.0, w=0.36, h=1.0),
                killfeed_enabled=True,
                killfeed_rect=NormalizedRect(x=0.74, y=0.04, w=0.25, h=0.22),
                pip_position="top_center",
                pip_scale=0.34,
                is_default=False,
            ),
            LayoutPresetCreate(
                name="Wide Tactical Clutch (Blurred BG)",
                template_type="blurred_backdrop",
                facecam_rect=NormalizedRect(x=0.015, y=0.68, w=0.24, h=0.28),
                gameplay_rect=NormalizedRect(x=0.0, y=0.0, w=1.0, h=1.0),
                killfeed_enabled=False,
                killfeed_rect=None,
                facecam_ratio=0.28,
                is_default=False,
            ),
        ]
        for preset in defaults:
            self.create_preset(preset)

    # ── Settings ─────────────────────────────────────────────────────────────

    def get_effective_settings(self) -> Settings:
        base = load_env_settings().model_dump()
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM app_settings").fetchall()
            for row in rows:
                k = row["key"]
                if k in base:
                    try:
                        base[k] = json.loads(row["value_json"])
                    except json.JSONDecodeError:
                        pass
        return Settings(**base)

    def update_settings(self, updates: dict[str, Any]) -> Settings:
        valid_keys = set(Settings.model_fields.keys())
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            for key, value in updates.items():
                if key not in valid_keys:
                    continue
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (key, json.dumps(value), now),
                )
        return self.get_effective_settings()

    # ── Quota Tracking ───────────────────────────────────────────────────────

    def get_today_quota(self) -> dict[str, int | str]:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM quota_usage WHERE date_utc = ?", (today,)
            ).fetchone()
            if not row:
                return {
                    "date_utc": today,
                    "youtube_units": 0,
                    "youtube_daily_limit": 10000,
                    "youtube_uploads": 0,
                    "instagram_uploads": 0,
                }
            return {
                "date_utc": row["date_utc"],
                "youtube_units": row["youtube_units"],
                "youtube_daily_limit": 10000,
                "youtube_uploads": row["youtube_uploads"],
                "instagram_uploads": row["instagram_uploads"],
            }

    def record_upload_quota(self, platform: str, youtube_units: int = 1600) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO quota_usage (date_utc, youtube_units, youtube_uploads, instagram_uploads)
                VALUES (?, 0, 0, 0)
                ON CONFLICT(date_utc) DO NOTHING
                """,
                (today,),
            )
            if platform == "youtube":
                conn.execute(
                    """
                    UPDATE quota_usage
                    SET youtube_units = youtube_units + ?, youtube_uploads = youtube_uploads + 1
                    WHERE date_utc = ?
                    """,
                    (youtube_units, today),
                )
            elif platform == "instagram":
                conn.execute(
                    """
                    UPDATE quota_usage
                    SET instagram_uploads = instagram_uploads + 1
                    WHERE date_utc = ?
                    """,
                    (today,),
                )

    # ── Layout Presets ───────────────────────────────────────────────────────

    def _row_to_preset(self, row: sqlite3.Row) -> LayoutPreset:
        killfeed_raw = row["killfeed_rect_json"]
        return LayoutPreset(
            id=row["id"],
            name=row["name"],
            template_type=row["template_type"],
            facecam_rect=NormalizedRect(**json.loads(row["facecam_rect_json"])),
            gameplay_rect=NormalizedRect(**json.loads(row["gameplay_rect_json"])),
            killfeed_enabled=bool(row["killfeed_enabled"]),
            killfeed_rect=NormalizedRect(**json.loads(killfeed_raw)) if killfeed_raw else None,
            facecam_ratio=row["facecam_ratio"],
            pip_position=row["pip_position"],
            pip_scale=row["pip_scale"],
            caption_style=CaptionStyle(**json.loads(row["caption_style_json"])),
            is_default=bool(row["is_default"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_presets(self) -> list[LayoutPreset]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM layout_presets ORDER BY is_default DESC, id ASC"
            ).fetchall()
            return [self._row_to_preset(r) for r in rows]

    def get_preset(self, preset_id: int) -> LayoutPreset | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM layout_presets WHERE id = ?", (preset_id,)
            ).fetchone()
            return self._row_to_preset(row) if row else None

    def get_default_preset(self) -> LayoutPreset:
        presets = self.list_presets()
        for p in presets:
            if p.is_default:
                return p
        return presets[0]

    def create_preset(self, payload: LayoutPresetCreate) -> LayoutPreset:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            if payload.is_default:
                conn.execute("UPDATE layout_presets SET is_default = 0")
            cur = conn.execute(
                """
                INSERT INTO layout_presets (
                    name, template_type, facecam_rect_json, gameplay_rect_json,
                    killfeed_enabled, killfeed_rect_json, facecam_ratio,
                    pip_position, pip_scale, caption_style_json, is_default,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.name,
                    payload.template_type,
                    payload.facecam_rect.model_dump_json(),
                    payload.gameplay_rect.model_dump_json(),
                    int(payload.killfeed_enabled),
                    payload.killfeed_rect.model_dump_json() if payload.killfeed_rect else None,
                    payload.facecam_ratio,
                    payload.pip_position,
                    payload.pip_scale,
                    payload.caption_style.model_dump_json(),
                    int(payload.is_default),
                    now,
                    now,
                ),
            )
            preset_id = cur.lastrowid
        assert preset_id is not None
        preset = self.get_preset(preset_id)
        assert preset is not None
        return preset

    def update_preset(self, preset_id: int, payload: LayoutPresetUpdate) -> LayoutPreset | None:
        existing = self.get_preset(preset_id)
        if not existing:
            return None
        merged = existing.model_dump()
        for k, v in payload.model_dump(exclude_unset=True).items():
            merged[k] = v
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            if merged.get("is_default"):
                conn.execute("UPDATE layout_presets SET is_default = 0")
            conn.execute(
                """
                UPDATE layout_presets
                SET name = ?, template_type = ?, facecam_rect_json = ?,
                    gameplay_rect_json = ?, killfeed_enabled = ?, killfeed_rect_json = ?,
                    facecam_ratio = ?, pip_position = ?, pip_scale = ?,
                    caption_style_json = ?, is_default = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    merged["template_type"],
                    NormalizedRect(**merged["facecam_rect"]).model_dump_json()
                    if isinstance(merged["facecam_rect"], dict)
                    else merged["facecam_rect"].model_dump_json(),
                    NormalizedRect(**merged["gameplay_rect"]).model_dump_json()
                    if isinstance(merged["gameplay_rect"], dict)
                    else merged["gameplay_rect"].model_dump_json(),
                    int(bool(merged["killfeed_enabled"])),
                    (
                        NormalizedRect(**merged["killfeed_rect"]).model_dump_json()
                        if isinstance(merged["killfeed_rect"], dict)
                        else merged["killfeed_rect"].model_dump_json()
                    )
                    if merged.get("killfeed_rect") is not None
                    else None,
                    merged["facecam_ratio"],
                    merged["pip_position"],
                    merged["pip_scale"],
                    CaptionStyle(**merged["caption_style"]).model_dump_json()
                    if isinstance(merged["caption_style"], dict)
                    else merged["caption_style"].model_dump_json(),
                    int(bool(merged["is_default"])),
                    now,
                    preset_id,
                ),
            )
        return self.get_preset(preset_id)

    def delete_preset(self, preset_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM layout_presets WHERE id = ?", (preset_id,))
            deleted = cur.rowcount > 0
            remaining = conn.execute("SELECT id, is_default FROM layout_presets").fetchall()
            if remaining and not any(r["is_default"] for r in remaining):
                conn.execute(
                    "UPDATE layout_presets SET is_default = 1 WHERE id = ?",
                    (remaining[0]["id"],),
                )
            return deleted

    # ── Clips ────────────────────────────────────────────────────────────────

    def _row_to_clip(self, row: sqlite3.Row, settings: Settings | None = None) -> ClipRecord:
        transcript_list = [
            CaptionSegment(**seg) for seg in json.loads(row["transcript_json"] or "[]")
        ]
        cols = set(row.keys())
        overlays_list: list[VideoOverlayItem] = []
        if "overlays_json" in cols and row["overlays_json"]:
            try:
                overlays_list = [
                    VideoOverlayItem(**ov) for ov in json.loads(row["overlays_json"] or "[]")
                ]
            except Exception:
                overlays_list = []

        def _bool_col(name: str, default_val: bool) -> bool:
            if name in cols and row[name] is not None:
                return bool(row[name])
            return default_val

        return ClipRecord(
            id=row["id"],
            trigger_source=row["trigger_source"],
            triggered_by=row["triggered_by"],
            note=row["note"],
            raw_path=row["raw_path"],
            rendered_path=row["rendered_path"],
            thumbnail_path=row["thumbnail_path"],
            status=row["status"],
            progress=row["progress"],
            error_message=row["error_message"],
            duration_sec=row["duration_sec"],
            start_sec=row["start_sec"],
            end_sec=row["end_sec"],
            peak_moment_sec=row["peak_moment_sec"] if "peak_moment_sec" in cols else None,
            hype_score=row["hype_score"],
            event_type=row["event_type"],
            valorant_tags=json.loads(row["valorant_tags_json"] or "[]"),
            title=row["title"],
            caption_hook=row["caption_hook"],
            thumbnail_hook=row["thumbnail_hook"] if "thumbnail_hook" in cols else "",
            description=row["description"],
            hashtags=json.loads(row["hashtags_json"] or "[]"),
            captions_enabled=bool(row["captions_enabled"]),
            intro_effect_enabled=_bool_col(
                "intro_effect_enabled",
                settings.intro_effect_enabled if settings else True,
            ),
            intro_effect_style=row["intro_effect_style"] if "intro_effect_style" in cols else None,
            outro_effect_style=row["outro_effect_style"] if "outro_effect_style" in cols else None,
            intro_sfx_enabled=_bool_col(
                "intro_sfx_enabled",
                settings.intro_sfx_enabled if settings else True,
            ),
            intro_sfx_track=row["intro_sfx_track"] if "intro_sfx_track" in cols else None,
            outro_audio_enabled=_bool_col(
                "outro_audio_enabled",
                (settings.outro_audio_enabled and settings.outro_audio_track != "none")
                if settings
                else False,
            ),
            outro_audio_track=row["outro_audio_track"] if "outro_audio_track" in cols else None,
            hook_banner_enabled=_bool_col(
                "hook_banner_enabled",
                settings.hook_banner_enabled if settings else True,
            ),
            reaction_zoom_enabled=_bool_col(
                "reaction_zoom_enabled",
                settings.reaction_zoom_enabled if settings else True,
            ),
            bgm_enabled=_bool_col(
                "bgm_enabled",
                settings.bgm_enabled if settings else True,
            ),
            bgm_track=row["bgm_track"] if "bgm_track" in cols else None,
            meme_stickers_enabled=_bool_col(
                "meme_stickers_enabled",
                settings.meme_stickers_enabled if settings else True,
            ),
            overlays=overlays_list,
            transcript=transcript_list,
            layout_preset_id=row["layout_preset_id"],
            ai_cover_path=row["ai_cover_path"] if "ai_cover_path" in cols else None,
            cover_interaction_id=row["cover_interaction_id"] if "cover_interaction_id" in cols else None,
            use_ai_cover=bool(row["use_ai_cover"]) if "use_ai_cover" in cols else True,
            youtube_video_id=row["youtube_video_id"],
            youtube_status=row["youtube_status"],
            youtube_url=row["youtube_url"],
            instagram_media_id=row["instagram_media_id"],
            instagram_status=row["instagram_status"],
            instagram_url=row["instagram_url"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_clip(
        self,
        *,
        trigger_source: str,
        raw_path: str,
        triggered_by: str = "",
        note: str = "",
        duration_sec: float = 0.0,
        start_sec: float = 0.0,
        end_sec: float = 0.0,
        layout_preset_id: int | None = None,
        title: str = "",
        hype_score: int = 0,
        event_type: str = "highlight",
        captions_enabled: bool = True,
    ) -> ClipRecord:
        now = utc_now_iso()
        if layout_preset_id is None:
            layout_preset_id = self.get_default_preset().id
        defaults = self.get_effective_settings()
        default_overlays_str = "[]"
        try:
            raw_ov = json.loads(defaults.default_overlays_json or "[]")
            if isinstance(raw_ov, list):
                valid_ov = [VideoOverlayItem(**item).model_dump() for item in raw_ov]
                default_overlays_str = json.dumps(valid_ov)
        except Exception:
            default_overlays_str = "[]"
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO clips (
                    trigger_source, triggered_by, note, raw_path, status, progress,
                    duration_sec, start_sec, end_sec, hype_score, event_type,
                    title, captions_enabled, intro_effect_enabled, intro_effect_style,
                    outro_effect_style, intro_sfx_enabled, intro_sfx_track,
                    outro_audio_enabled, outro_audio_track,
                    hook_banner_enabled, reaction_zoom_enabled, bgm_enabled, bgm_track,
                    meme_stickers_enabled, overlays_json, layout_preset_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'captured', 5, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trigger_source,
                    triggered_by,
                    note,
                    raw_path,
                    duration_sec,
                    start_sec,
                    end_sec,
                    hype_score,
                    event_type,
                    title,
                    int(captions_enabled),
                    int(defaults.intro_effect_enabled and defaults.intro_effect_style != "none"),
                    None,
                    None,
                    int(defaults.intro_sfx_enabled and defaults.intro_sfx_preset != "none"),
                    None,
                    int(defaults.outro_audio_enabled and defaults.outro_audio_track != "none"),
                    None,
                    int(defaults.hook_banner_enabled),
                    int(defaults.reaction_zoom_enabled),
                    int(defaults.bgm_enabled and defaults.bgm_track != "none"),
                    None,
                    int(defaults.meme_stickers_enabled),
                    default_overlays_str,
                    layout_preset_id,
                    now,
                    now,
                ),
            )
            clip_id = cur.lastrowid
        assert clip_id is not None
        clip = self.get_clip(clip_id)
        assert clip is not None
        return clip

    def get_clip(self, clip_id: int) -> ClipRecord | None:
        settings = self.get_effective_settings()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
            return self._row_to_clip(row, settings=settings) if row else None

    def list_clips(
        self,
        status: str | None = None,
        sort_by: str = "newest",
        limit: int = 100,
    ) -> list[ClipRecord]:
        order_clause = "ORDER BY hype_score DESC, id DESC" if sort_by == "hype" else "ORDER BY id DESC"
        settings = self.get_effective_settings()
        with self._lock, self._connect() as conn:
            if status and status != "all":
                rows = conn.execute(
                    f"SELECT * FROM clips WHERE status = ? {order_clause} LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT * FROM clips {order_clause} LIMIT ?", (limit,)
                ).fetchall()
            return [self._row_to_clip(r, settings=settings) for r in rows]

    def update_clip(self, clip_id: int, **fields: Any) -> ClipRecord | None:
        if not fields:
            return self.get_clip(clip_id)
        column_map = {
            "valorant_tags": ("valorant_tags_json", lambda v: json.dumps(v)),
            "hashtags": ("hashtags_json", lambda v: json.dumps(v)),
            "transcript": (
                "transcript_json",
                lambda v: json.dumps(
                    [seg.model_dump() if isinstance(seg, CaptionSegment) else seg for seg in v]
                ),
            ),
            "captions_enabled": ("captions_enabled", lambda v: int(bool(v))),
            "intro_effect_enabled": ("intro_effect_enabled", lambda v: int(bool(v))),
            "intro_effect_style": ("intro_effect_style", lambda v: (v.strip() or None) if isinstance(v, str) else v),
            "outro_effect_style": ("outro_effect_style", lambda v: (v.strip() or None) if isinstance(v, str) else v),
            "intro_sfx_enabled": ("intro_sfx_enabled", lambda v: int(bool(v))),
            "intro_sfx_track": ("intro_sfx_track", lambda v: (v.strip() or None) if isinstance(v, str) else v),
            "outro_audio_enabled": ("outro_audio_enabled", lambda v: int(bool(v))),
            "outro_audio_track": ("outro_audio_track", lambda v: (v.strip() or None) if isinstance(v, str) else v),
            "hook_banner_enabled": ("hook_banner_enabled", lambda v: int(bool(v))),
            "reaction_zoom_enabled": ("reaction_zoom_enabled", lambda v: int(bool(v))),
            "bgm_enabled": ("bgm_enabled", lambda v: int(bool(v))),
            "meme_stickers_enabled": ("meme_stickers_enabled", lambda v: int(bool(v))),
            "overlays": (
                "overlays_json",
                lambda v: json.dumps(
                    [ov.model_dump() if isinstance(ov, VideoOverlayItem) else ov for ov in v]
                ),
            ),
            "bgm_track": ("bgm_track", lambda v: (v.strip() or None) if isinstance(v, str) else v),
            "use_ai_cover": ("use_ai_cover", lambda v: int(bool(v))),
        }
        set_parts: list[str] = []
        values: list[Any] = []
        for k, v in fields.items():
            if k in column_map:
                col, fn = column_map[k]
                set_parts.append(f"{col} = ?")
                values.append(fn(v))
            else:
                set_parts.append(f"{k} = ?")
                values.append(v)
        set_parts.append("updated_at = ?")
        values.append(utc_now_iso())
        values.append(clip_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE clips SET {', '.join(set_parts)} WHERE id = ?",
                values,
            )
        return self.get_clip(clip_id)

    def delete_clip(self, clip_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM clips WHERE id = ?", (clip_id,))
            return cur.rowcount > 0

    # ── Scan Jobs ────────────────────────────────────────────────────────────

    def _row_to_scan_job(self, row: sqlite3.Row) -> ScanJobRecord:
        candidates = [
            ScanCandidate(**c) for c in json.loads(row["candidates_json"] or "[]")
        ]
        return ScanJobRecord(
            id=row["id"],
            source_type=row["source_type"],
            source_path_or_url=row["source_path_or_url"],
            status=row["status"],
            progress=row["progress"],
            error_message=row["error_message"],
            candidates=candidates,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_scan_job(self, source_type: str, source_path_or_url: str) -> ScanJobRecord:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO scan_jobs (source_type, source_path_or_url, status, progress, created_at, updated_at)
                VALUES (?, ?, 'pending', 0, ?, ?)
                """,
                (source_type, source_path_or_url, now, now),
            )
            job_id = cur.lastrowid
        assert job_id is not None
        job = self.get_scan_job(job_id)
        assert job is not None
        return job

    def get_scan_job(self, job_id: int) -> ScanJobRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM scan_jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_scan_job(row) if row else None

    def list_scan_jobs(self, limit: int = 30) -> list[ScanJobRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scan_jobs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_scan_job(r) for r in rows]

    def update_scan_job(self, job_id: int, **fields: Any) -> ScanJobRecord | None:
        set_parts: list[str] = []
        values: list[Any] = []
        for k, v in fields.items():
            if k == "candidates":
                set_parts.append("candidates_json = ?")
                values.append(
                    json.dumps(
                        [c.model_dump() if isinstance(c, ScanCandidate) else c for c in v]
                    )
                )
            else:
                set_parts.append(f"{k} = ?")
                values.append(v)
        set_parts.append("updated_at = ?")
        values.append(utc_now_iso())
        values.append(job_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE scan_jobs SET {', '.join(set_parts)} WHERE id = ?",
                values,
            )
        return self.get_scan_job(job_id)

    def delete_scan_job(self, job_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM scan_jobs WHERE id = ?", (job_id,))
            return cur.rowcount > 0

    # ── Generated Thumbnails (AI Studio) ─────────────────────────────────────

    def _row_to_thumbnail(self, row: sqlite3.Row) -> GeneratedThumbnailRecord:
        return GeneratedThumbnailRecord(
            id=row["id"],
            clip_id=row["clip_id"],
            aspect_ratio=row["aspect_ratio"],
            style_preset=row["style_preset"],
            hook_text=row["hook_text"],
            prompt_used=row["prompt_used"],
            source_frame_path=row["source_frame_path"],
            output_path=row["output_path"],
            interaction_id=row["interaction_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_thumbnail(
        self,
        *,
        aspect_ratio: str,
        style_preset: str,
        hook_text: str,
        output_path: str,
        prompt_used: str = "",
        source_frame_path: str = "",
        interaction_id: str | None = None,
        clip_id: int | None = None,
    ) -> GeneratedThumbnailRecord:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO generated_thumbnails (
                    clip_id, aspect_ratio, style_preset, hook_text, prompt_used,
                    source_frame_path, output_path, interaction_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id,
                    aspect_ratio,
                    style_preset,
                    hook_text,
                    prompt_used,
                    source_frame_path,
                    output_path,
                    interaction_id,
                    now,
                    now,
                ),
            )
            thumb_id = cur.lastrowid
        assert thumb_id is not None
        rec = self.get_thumbnail(thumb_id)
        assert rec is not None
        return rec

    def get_thumbnail(self, thumb_id: int) -> GeneratedThumbnailRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM generated_thumbnails WHERE id = ?", (thumb_id,)
            ).fetchone()
            return self._row_to_thumbnail(row) if row else None

    def list_thumbnails(self, limit: int = 50) -> list[GeneratedThumbnailRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM generated_thumbnails ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_thumbnail(r) for r in rows]

    def update_thumbnail(self, thumb_id: int, **fields: Any) -> GeneratedThumbnailRecord | None:
        if not fields:
            return self.get_thumbnail(thumb_id)
        set_parts = [f"{k} = ?" for k in fields.keys()]
        values = list(fields.values())
        set_parts.append("updated_at = ?")
        values.append(utc_now_iso())
        values.append(thumb_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE generated_thumbnails SET {', '.join(set_parts)} WHERE id = ?",
                values,
            )
        return self.get_thumbnail(thumb_id)

    def delete_thumbnail(self, thumb_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM generated_thumbnails WHERE id = ?", (thumb_id,))
            return cur.rowcount > 0

    # ── Scheduled Posts (Smart Peak-Time Drip Queue) ─────────────────────────

    def _row_to_scheduled_post(self, row: sqlite3.Row) -> ScheduledPostRecord:
        return ScheduledPostRecord(
            id=row["id"],
            clip_id=row["clip_id"],
            clip_title=row["clip_title"] if "clip_title" in row.keys() and row["clip_title"] else f"Clip #{row['clip_id']}",
            platform=row["platform"],
            scheduled_for_utc=row["scheduled_for_utc"],
            scheduled_for_local=row["scheduled_for_local"],
            timezone_name=row["timezone_name"],
            privacy_status=row["privacy_status"],
            status=row["status"],
            youtube_native_scheduled=bool(row["youtube_native_scheduled"]),
            published_url=row["published_url"],
            error_message=row["error_message"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_scheduled_post(
        self,
        *,
        clip_id: int,
        platform: str,
        scheduled_for_utc: str,
        scheduled_for_local: str,
        timezone_name: str = "Asia/Kolkata",
        privacy_status: str = "public",
        status: str = "scheduled",
        youtube_native_scheduled: bool = False,
        published_url: str | None = None,
    ) -> ScheduledPostRecord:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO scheduled_posts (
                    clip_id, platform, scheduled_for_utc, scheduled_for_local,
                    timezone_name, privacy_status, status, youtube_native_scheduled,
                    published_url, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id,
                    platform,
                    scheduled_for_utc,
                    scheduled_for_local,
                    timezone_name,
                    privacy_status,
                    status,
                    int(youtube_native_scheduled),
                    published_url,
                    now,
                    now,
                ),
            )
            post_id = cur.lastrowid
        assert post_id is not None
        rec = self.get_scheduled_post(post_id)
        assert rec is not None
        return rec

    def get_scheduled_post(self, post_id: int) -> ScheduledPostRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT sp.*, c.title AS clip_title
                FROM scheduled_posts sp
                LEFT JOIN clips c ON c.id = sp.clip_id
                WHERE sp.id = ?
                """,
                (post_id,),
            ).fetchone()
            return self._row_to_scheduled_post(row) if row else None

    def list_scheduled_posts(
        self,
        *,
        status: str | None = None,
        platform: str | None = None,
        limit: int = 100,
    ) -> list[ScheduledPostRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if status and status != "all":
            clauses.append("sp.status = ?")
            params.append(status)
        if platform and platform != "all":
            clauses.append("sp.platform = ?")
            params.append(platform)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT sp.*, c.title AS clip_title
                FROM scheduled_posts sp
                LEFT JOIN clips c ON c.id = sp.clip_id
                {where_sql}
                ORDER BY sp.scheduled_for_utc ASC, sp.id ASC
                LIMIT ?
                """,
                params,
            ).fetchall()
            return [self._row_to_scheduled_post(r) for r in rows]

    def update_scheduled_post(self, post_id: int, **fields: Any) -> ScheduledPostRecord | None:
        if not fields:
            return self.get_scheduled_post(post_id)
        set_parts: list[str] = []
        values: list[Any] = []
        for k, v in fields.items():
            if k == "youtube_native_scheduled":
                set_parts.append(f"{k} = ?")
                values.append(int(bool(v)))
            else:
                set_parts.append(f"{k} = ?")
                values.append(v)
        set_parts.append("updated_at = ?")
        values.append(utc_now_iso())
        values.append(post_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE scheduled_posts SET {', '.join(set_parts)} WHERE id = ?",
                values,
            )
        return self.get_scheduled_post(post_id)

    def delete_scheduled_post(self, post_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM scheduled_posts WHERE id = ?", (post_id,))
            return cur.rowcount > 0
