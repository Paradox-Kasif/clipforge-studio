"""Configuration and directory paths for ClipForge."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Prevent black console/cmd windows from flashing when spawning ffmpeg/ffprobe/cloudflared on Windows
NO_WINDOW_FLAGS: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY_NO_WINDOW_FLAGS: int = NO_WINDOW_FLAGS | getattr(
    subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0
)


IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN:
    APP_ROOT = Path(sys.executable).resolve().parent
    BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", APP_ROOT)).resolve()
    PROJECT_ROOT = BUNDLE_ROOT
    DATA_DIR = Path(
        os.environ.get("CLIPFORGE_DATA_DIR")
        or (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ClipForge Studio" / "data")
    )
    # Prepend bundled bin/ (ffmpeg, ffprobe, cloudflared) to PATH automatically
    for _bin_dir in (APP_ROOT / "bin", BUNDLE_ROOT / "bin"):
        if _bin_dir.is_dir():
            _bstr = str(_bin_dir)
            if _bstr not in os.environ.get("PATH", ""):
                os.environ["PATH"] = _bstr + os.pathsep + os.environ.get("PATH", "")
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    APP_ROOT = PROJECT_ROOT
    BUNDLE_ROOT = PROJECT_ROOT
    DATA_DIR = Path(os.environ.get("CLIPFORGE_DATA_DIR") or (PROJECT_ROOT / "data"))

RAW_CLIPS_DIR = DATA_DIR / "raw"
RENDERED_CLIPS_DIR = DATA_DIR / "rendered"
THUMBS_DIR = DATA_DIR / "thumbnails"
CAPTIONS_DIR = DATA_DIR / "captions"
FRAMES_DIR = DATA_DIR / "frames"
TOKENS_DIR = DATA_DIR / "tokens"
TEMP_DIR = DATA_DIR / "temp"
DB_PATH = DATA_DIR / "clipforge.db"


def ensure_data_dirs() -> None:
    """Create all runtime storage directories if missing."""
    for d in (
        DATA_DIR,
        RAW_CLIPS_DIR,
        RENDERED_CLIPS_DIR,
        THUMBS_DIR,
        CAPTIONS_DIR,
        FRAMES_DIR,
        TOKENS_DIR,
        TEMP_DIR,
    ):
        d.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    """Default environment-backed settings; runtime overrides are stored in SQLite."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    clipforge_host: str = Field(default="127.0.0.1")
    clipforge_port: int = Field(default=8000)

    # OBS WebSocket v5
    obs_host: str = Field(default="127.0.0.1")
    obs_port: int = Field(default=4455)
    obs_password: str = Field(default="")
    obs_replay_dir: str = Field(default="")
    obs_replay_buffer_duration_sec: int = Field(default=120)

    # Triggers
    clip_commands: str = Field(default="!clip,!clutch")
    clip_global_cooldown_sec: int = Field(default=30)
    clip_user_cooldown_sec: int = Field(default=60)
    hotkey_combo: str = Field(default="<ctrl>+<alt>+<f9>")
    hotkey_enabled: bool = Field(default=True)
    raw_replay_hotkey_combo: str = Field(default="<ctrl>+<alt>+<f10>")
    raw_replay_hotkey_enabled: bool = Field(default=True)
    voice_clip_enabled: bool = Field(default=False)
    voice_clip_phrases: str = Field(
        default="clip that,clip it,clip this,save that clip,clipforge"
    )
    voice_clip_device: str = Field(default="")
    voice_clip_sensitivity: float = Field(default=0.018)
    voice_clip_cooldown_sec: int = Field(default=20)
    chat_spike_enabled: bool = Field(default=True)
    chat_spike_min_messages: int = Field(default=8)
    chat_spike_multiplier: float = Field(default=3.0)
    chat_hype_keywords: str = Field(
        default="ace,clutch,4k,3k,insane,omg,wtf,sheesh,goat,clip,crazy,no way,lets go,gg,w"
    )
    kick_channel_slug: str = Field(default="")
    kick_chatroom_id: str = Field(default="")

    # Gemini AI
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-4-hydrogen")
    gemini_enabled: bool = Field(default=True)
    content_language_style: str = Field(default="hinglish_gaming")  # hinglish_gaming | global_english
    thumbnail_engine: str = Field(default="pro_esports")  # pro_esports | cloudflare_flux | gemini_nano_banana
    gemini_image_model: str = Field(default="gemini-nano-banana-2.1")  # gemini-nano-banana-2.1 | gemini-nano-banana-3 | gemini-3.1-flash-lite-image
    cloudflare_account_id: str = Field(default="")
    cloudflare_api_token: str = Field(default="")
    auto_generate_ai_cover: bool = Field(default=False)

    # Video rendering
    preferred_encoder: str = Field(default="h264_nvenc")
    output_fps: int = Field(default=60)
    game_safe_priority: bool = Field(default=True)
    pause_renders_in_game: bool = Field(default=False)
    default_caption_engine: str = Field(default="auto")  # auto | whisper | gemini | off
    captions_enabled_by_default: bool = Field(default=True)
    default_clip_duration_sec: int = Field(default=45)
    intro_effect_enabled: bool = Field(default=True)
    intro_effect_style: str = Field(default="zoom_flash")
    outro_effect_enabled: bool = Field(default=False)
    outro_effect_style: str = Field(default="none")
    intro_sfx_enabled: bool = Field(default=True)
    intro_sfx_preset: str = Field(default="esports_whoosh_pop")  # built-in preset | custom:<filename> | none
    intro_audio_duration_sec: float = Field(default=3.5)
    intro_audio_volume: float = Field(default=0.82)
    outro_audio_enabled: bool = Field(default=False)
    outro_audio_track: str = Field(default="none")  # built-in preset | custom:<filename> | none
    outro_audio_duration_sec: float = Field(default=3.0)
    outro_audio_volume: float = Field(default=0.68)

    # Virality & Retention Enhancements (Hook Banner, Reaction Zoom, Auto-Ducked BGM)
    hook_banner_enabled: bool = Field(default=True)
    hook_banner_duration_sec: float = Field(default=2.5)
    reaction_zoom_enabled: bool = Field(default=True)
    bgm_enabled: bool = Field(default=True)
    bgm_track: str = Field(default="phonk_pulse")  # phonk_pulse | cyber_tension | chill_hype | custom:<filename> | none
    bgm_volume: float = Field(default=0.18)

    # Emotion-matched cat meme stickers anchored near invoking caption words
    meme_stickers_enabled: bool = Field(default=True)
    meme_stickers_dir: str = Field(default="data/assets/cat_memes")
    meme_sticker_size: int = Field(default=132)  # compact sticker max height in px on 1080x1920
    meme_sticker_min_gap_sec: float = Field(default=3.0)
    meme_sticker_max_per_clip: int = Field(default=8)
    default_overlays_json: str = Field(default="[]")  # optional global brand logo / copyright watermarks

    # Smart Peak-Time Drip Scheduler
    scheduler_timezone: str = Field(default="Asia/Kolkata")
    scheduler_peak_slots: str = Field(default="12:30,18:30,21:30")
    scheduler_min_gap_hours: int = Field(default=3)
    scheduler_use_youtube_native_publish_at: bool = Field(default=True)

    # Discord Auto-Drop & Going Live Webhook
    discord_webhook_url: str = Field(default="")
    discord_auto_drop_enabled: bool = Field(default=True)
    discord_auto_live_alert: bool = Field(default=False)
    discord_role_ping: str = Field(default="")  # e.g. @everyone or <@&1234567890>
    discord_live_message: str = Field(default="Valorant Ranked Grind is LIVE! Jump in and type !clip for insane plays!")

    # YouTube Shorts
    youtube_client_secrets_path: str = Field(default="data/tokens/client_secrets.json")
    youtube_default_privacy: str = Field(default="unlisted")
    youtube_auto_publish: bool = Field(default=False)
    youtube_auto_publish_min_hype: int = Field(default=85)

    # Instagram Reels
    instagram_user_id: str = Field(default="")
    instagram_access_token: str = Field(default="")
    instagram_staging_provider: str = Field(default="cloudflare_tunnel")  # cloudflare_tunnel | s3 | custom_url
    public_media_base_url: str = Field(default="")
    instagram_auto_publish: bool = Field(default=False)
    instagram_auto_publish_min_hype: int = Field(default=85)

    # Optional S3 / Cloudflare R2 staging
    s3_endpoint_url: str = Field(default="")
    s3_bucket: str = Field(default="")
    s3_access_key_id: str = Field(default="")
    s3_secret_access_key: str = Field(default="")
    s3_public_base_url: str = Field(default="")

    def to_public_dict(self) -> dict[str, Any]:
        """Return full configuration dictionary for settings UI."""
        return self.model_dump()


def load_env_settings() -> Settings:
    ensure_data_dirs()
    return Settings()


def resolve_project_path(path_str: str) -> Path:
    """Resolve relative paths across both source checkout and frozen Windows desktop app."""
    p = Path(path_str)
    if p.is_absolute():
        return p
    parts = p.parts
    if parts and parts[0].lower() == "data":
        rel_sub = Path(*parts[1:]) if len(parts) > 1 else Path(".")
        user_candidate = DATA_DIR / rel_sub
        if user_candidate.exists():
            return user_candidate
        # Fall back to read-only bundled assets (e.g. bundled 2,170 cat_memes) in installed app
        for base in (APP_ROOT, BUNDLE_ROOT):
            bundled = base / p
            if bundled.exists():
                return bundled
        return user_candidate
    return PROJECT_ROOT / p
