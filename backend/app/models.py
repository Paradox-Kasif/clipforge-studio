"""Pydantic domain models for ClipForge."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class NormalizedRect(BaseModel):
    """Normalized rectangle (0.0 to 1.0 relative to source video dimensions)."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)


class CaptionStyle(BaseModel):
    """Visual styling for burned-in ASS captions."""

    font_name: str = Field(default="Arial Black")
    font_size: int = Field(default=64, ge=24, le=120)
    primary_color: str = Field(default="#FFFFFF")
    highlight_color: str = Field(default="#FFE600")
    outline_color: str = Field(default="#0A0A0F")
    outline_width: int = Field(default=5, ge=0, le=12)
    margin_bottom: int = Field(default=340, ge=80, le=900)
    uppercase: bool = Field(default=True)
    words_per_line: int = Field(default=3, ge=1, le=8)


class LayoutPresetBase(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    template_type: Literal["split_stacked", "fullscreen_pip", "blurred_backdrop"] = "split_stacked"
    facecam_rect: NormalizedRect = Field(
        default_factory=lambda: NormalizedRect(x=0.015, y=0.68, w=0.24, h=0.28)
    )
    gameplay_rect: NormalizedRect = Field(
        default_factory=lambda: NormalizedRect(x=0.22, y=0.0, w=0.56, h=1.0)
    )
    killfeed_enabled: bool = Field(default=True)
    killfeed_rect: NormalizedRect | None = Field(
        default_factory=lambda: NormalizedRect(x=0.74, y=0.04, w=0.25, h=0.22)
    )
    facecam_ratio: float = Field(default=0.32, ge=0.18, le=0.5)
    pip_position: Literal["top_center", "top_left", "top_right"] = "top_center"
    pip_scale: float = Field(default=0.34, ge=0.18, le=0.55)
    caption_style: CaptionStyle = Field(default_factory=CaptionStyle)
    is_default: bool = Field(default=False)


class LayoutPresetCreate(LayoutPresetBase):
    pass


class LayoutPresetUpdate(BaseModel):
    name: str | None = None
    template_type: Literal["split_stacked", "fullscreen_pip", "blurred_backdrop"] | None = None
    facecam_rect: NormalizedRect | None = None
    gameplay_rect: NormalizedRect | None = None
    killfeed_enabled: bool | None = None
    killfeed_rect: NormalizedRect | None = None
    facecam_ratio: float | None = Field(default=None, ge=0.18, le=0.5)
    pip_position: Literal["top_center", "top_left", "top_right"] | None = None
    pip_scale: float | None = Field(default=None, ge=0.18, le=0.55)
    caption_style: CaptionStyle | None = None
    is_default: bool | None = None


class LayoutPreset(LayoutPresetBase):
    id: int
    created_at: str
    updated_at: str


class CaptionWord(BaseModel):
    word: str
    start: float
    end: float


class CaptionSegment(BaseModel):
    start: float
    end: float
    text: str
    words: list[CaptionWord] = Field(default_factory=list)


class VideoOverlayItem(BaseModel):
    """Custom brand logo, image, or copyright text overlay placed on a 9:16 clip."""

    id: str = Field(min_length=1, max_length=64)
    kind: Literal["image", "text"] = "image"
    label: str = ""
    asset_filename: str | None = None
    text: str = ""
    x: float = Field(default=0.05, ge=0.0, le=0.95)
    y: float = Field(default=0.04, ge=0.0, le=0.95)
    scale: float = Field(default=0.22, ge=0.05, le=0.75)
    opacity: float = Field(default=0.88, ge=0.1, le=1.0)
    start_sec: float | None = Field(default=None, ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    color: str = "#FFFFFF"
    enabled: bool = True


ClipStatus = Literal[
    "captured",
    "analyzing",
    "queued",
    "rendering",
    "ready",
    "publishing",
    "published",
    "failed",
]

TriggerSource = Literal[
    "chat_clip",
    "chat_spike",
    "hotkey",
    "voice_clip",
    "manual",
    "vod_scan",
    "simulation",
]


class ClipRecord(BaseModel):
    id: int
    trigger_source: TriggerSource
    triggered_by: str = ""
    note: str = ""
    raw_path: str
    rendered_path: str | None = None
    thumbnail_path: str | None = None
    status: ClipStatus = "captured"
    progress: int = 0
    error_message: str | None = None
    duration_sec: float = 0.0
    start_sec: float = 0.0
    end_sec: float = 0.0
    peak_moment_sec: float | None = None
    hype_score: int = 0
    event_type: str = "highlight"
    valorant_tags: list[str] = Field(default_factory=list)
    title: str = ""
    caption_hook: str = ""
    thumbnail_hook: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    captions_enabled: bool = True
    intro_effect_enabled: bool = True
    intro_effect_style: str | None = None
    outro_effect_style: str | None = None
    intro_sfx_enabled: bool = True
    intro_sfx_track: str | None = None
    outro_audio_enabled: bool = False
    outro_audio_track: str | None = None
    hook_banner_enabled: bool = True
    reaction_zoom_enabled: bool = True
    bgm_enabled: bool = True
    bgm_track: str | None = None
    meme_stickers_enabled: bool = True
    overlays: list[VideoOverlayItem] = Field(default_factory=list)
    transcript: list[CaptionSegment] = Field(default_factory=list)
    layout_preset_id: int | None = None
    ai_cover_path: str | None = None
    cover_interaction_id: str | None = None
    use_ai_cover: bool = True
    youtube_video_id: str | None = None
    youtube_status: str = "not_published"
    youtube_url: str | None = None
    instagram_media_id: str | None = None
    instagram_status: str = "not_published"
    instagram_url: str | None = None
    created_at: str
    updated_at: str


class ClipUpdateRequest(BaseModel):
    title: str | None = None
    caption_hook: str | None = None
    thumbnail_hook: str | None = None
    description: str | None = None
    hashtags: list[str] | None = None
    start_sec: float | None = Field(default=None, ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    captions_enabled: bool | None = None
    intro_effect_enabled: bool | None = None
    intro_effect_style: str | None = None
    outro_effect_style: str | None = None
    intro_sfx_enabled: bool | None = None
    intro_sfx_track: str | None = None
    outro_audio_enabled: bool | None = None
    outro_audio_track: str | None = None
    hook_banner_enabled: bool | None = None
    reaction_zoom_enabled: bool | None = None
    bgm_enabled: bool | None = None
    bgm_track: str | None = None
    meme_stickers_enabled: bool | None = None
    overlays: list[VideoOverlayItem] | None = None
    use_ai_cover: bool | None = None
    transcript: list[CaptionSegment] | None = None
    layout_preset_id: int | None = None


class ThumbnailGenerateRequest(BaseModel):
    source_type: Literal["obs", "clip", "frame", "demo"] = "demo"
    clip_id: int | None = None
    frame_filename: str | None = None
    frame_sec: float | None = Field(default=None, ge=0.0)
    aspect_ratio: Literal["16:9", "9:16"] = "16:9"
    style_preset: Literal["esports_crimson", "shock_reaction", "tactical_clean", "neon_hype"] = "esports_crimson"
    hook_text: str = Field(default="BHAI 1v4?!", min_length=1, max_length=60)
    badge_text: str = ""
    extra_instructions: str = ""
    auto_art_direct: bool = False
    include_facecam: bool | None = None  # Defaults to False for 9:16 covers, True for 16:9 thumbnails
    use_ai_cutout: bool = True
    engine_mode: Literal["auto", "pro_esports", "cloudflare_flux", "gemini_nano_banana"] = "auto"
    use_fallback_local: bool = False


class ClipCoverGenerateRequest(BaseModel):
    hook_text: str | None = None
    badge_text: str = ""
    frame_sec: float | None = Field(default=None, ge=0.0)
    style_preset: Literal["esports_crimson", "shock_reaction", "tactical_clean", "neon_hype"] = "esports_crimson"
    extra_instructions: str = ""
    auto_art_direct: bool = False
    include_facecam: bool = False
    use_ai_cutout: bool = True
    engine_mode: Literal["auto", "pro_esports", "cloudflare_flux", "gemini_nano_banana"] = "auto"
    use_fallback_local: bool = False


class ThumbnailRefineRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=400)


class GeneratedThumbnailRecord(BaseModel):
    id: int
    clip_id: int | None = None
    aspect_ratio: Literal["16:9", "9:16"]
    style_preset: str
    hook_text: str
    prompt_used: str = ""
    source_frame_path: str = ""
    output_path: str
    interaction_id: str | None = None
    created_at: str
    updated_at: str


class PublishRequest(BaseModel):
    platforms: list[Literal["youtube", "instagram"]] = Field(default_factory=lambda: ["youtube"])
    privacy_status: Literal["public", "unlisted", "private"] | None = None
    schedule_iso: str | None = None


class ManualClipRequest(BaseModel):
    note: str = ""
    triggered_by: str = "Streamer"


class ChatConnectRequest(BaseModel):
    stream_url_or_id: str


class KickConnectRequest(BaseModel):
    channel_or_url: str
    chatroom_id: int | None = None


class VodScanRequest(BaseModel):
    source_type: Literal["local_file", "youtube_url", "kick_url"]
    source_path_or_url: str
    max_candidates: int = Field(default=5, ge=1, le=20)
    clip_window_sec: int = Field(default=45, ge=15, le=90)
    verify_with_gemini: bool = Field(default=True)
    layout_preset_id: int | None = None


class ScanCandidate(BaseModel):
    index: int
    peak_sec: float
    start_sec: float
    end_sec: float
    audio_score: float
    hype_score: int = 0
    event_type: str = "audio_peak"
    title: str = ""
    summary: str = ""
    extracted_clip_id: int | None = None


class ScanJobRecord(BaseModel):
    id: int
    source_type: str
    source_path_or_url: str
    status: Literal["pending", "downloading", "scanning_audio", "analyzing_ai", "completed", "failed"]
    progress: int = 0
    error_message: str | None = None
    candidates: list[ScanCandidate] = Field(default_factory=list)
    created_at: str
    updated_at: str


class SettingsPatchRequest(BaseModel):
    updates: dict[str, Any]


ScheduledStatus = Literal["scheduled", "publishing", "published", "failed", "cancelled"]


class ScheduledPostRecord(BaseModel):
    id: int
    clip_id: int
    clip_title: str = ""
    platform: Literal["youtube", "instagram"]
    scheduled_for_utc: str
    scheduled_for_local: str
    timezone_name: str = "Asia/Kolkata"
    privacy_status: Literal["public", "unlisted", "private"] = "public"
    status: ScheduledStatus = "scheduled"
    youtube_native_scheduled: bool = False
    published_url: str | None = None
    error_message: str | None = None
    created_at: str
    updated_at: str


class ScheduleClipRequest(BaseModel):
    clip_id: int
    platforms: list[Literal["youtube", "instagram"]] = Field(default_factory=lambda: ["youtube", "instagram"])
    scheduled_for_iso: str | None = None  # Omit to auto-pick next peak slot!
    privacy_status: Literal["public", "unlisted", "private"] = "public"
    use_youtube_native: bool | None = None


class AutoScheduleAllRequest(BaseModel):
    platforms: list[Literal["youtube", "instagram"]] = Field(default_factory=lambda: ["youtube", "instagram"])
    privacy_status: Literal["public", "unlisted", "private"] = "public"
    max_clips: int = Field(default=10, ge=1, le=30)


class DiscordLiveAlertRequest(BaseModel):
    stream_url: str
    stream_title: str = "LIVE Valorant Ranked Grind!"
    custom_message: str = ""
    attach_obs_frame: bool = True
