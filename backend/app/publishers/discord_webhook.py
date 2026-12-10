"""Discord Webhook integration for Auto-Dropping published Shorts/Reels and Going Live alerts."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from ..models import ClipRecord

logger = logging.getLogger(__name__)


def _post_discord_webhook(
    webhook_url: str,
    payload: dict[str, Any],
    *,
    attachment_path: Path | None = None,
    attachment_name: str = "cover.jpg",
) -> dict[str, Any]:
    url = webhook_url.strip()
    if not url.startswith("https://discord.com/api/webhooks/") and not url.startswith(
        "https://discordapp.com/api/webhooks/"
    ):
        raise ValueError(
            "Invalid Discord Webhook URL. Copy it from Discord Channel Settings -> Integrations -> Webhooks."
        )

    with httpx.Client(timeout=20.0) as client:
        if attachment_path and attachment_path.exists():
            img_bytes = attachment_path.read_bytes()
            resp = client.post(
                url,
                data={"payload_json": json.dumps(payload)},
                files={"files[0]": (attachment_name, img_bytes, "image/jpeg")},
            )
        else:
            resp = client.post(url, json=payload)

    if resp.status_code not in {200, 201, 204}:
        raise RuntimeError(f"Discord webhook returned HTTP {resp.status_code}: {resp.text[:300]}")
    return {"ok": True, "status_code": resp.status_code}


def send_discord_clip_drop(
    webhook_url: str,
    clip: ClipRecord,
    *,
    youtube_url: str | None = None,
    instagram_url: str | None = None,
    role_ping: str = "",
) -> dict[str, Any]:
    """Post a rich Valorant clip embed to Discord whenever a Short or Reel is published."""
    yt = youtube_url or clip.youtube_url
    ig = instagram_url or clip.instagram_url

    links: list[str] = []
    if yt:
        links.append(f"▶️ **[Watch on YouTube Shorts]({yt})**")
    if ig:
        links.append(f"📸 **[Watch on Instagram Reels]({ig})**")

    desc_lines: list[str] = []
    if clip.caption_hook:
        desc_lines.append(f"**{clip.caption_hook}**")
    if links:
        desc_lines.append("\n".join(links))
    if clip.hashtags:
        desc_lines.append(" ".join(f"#{t.lstrip('#')}" for t in clip.hashtags[:6]))

    cover_file: Path | None = None
    for cand in (clip.ai_cover_path, clip.thumbnail_path):
        if cand and Path(cand).exists():
            cover_file = Path(cand)
            break

    embed: dict[str, Any] = {
        "title": f"🔥 {clip.title or f'New Valorant Clip #{clip.id}'}",
        "description": "\n\n".join(desc_lines) or "Fresh Valorant highlight just dropped!",
        "color": 0xFF4655,  # Valorant Crimson
        "fields": [
            {"name": "🔥 Hype Score", "value": f"**{clip.hype_score}/100**", "inline": True},
            {"name": "🎯 Moment", "value": clip.event_type.replace("_", " ").upper(), "inline": True},
            {"name": "✂️ Clipped By", "value": clip.triggered_by or "Auto Hype", "inline": True},
        ],
        "footer": {"text": "ClipForge Auto-Drop • Show some love in the first 30 mins!"},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if yt:
        embed["url"] = yt
    elif ig:
        embed["url"] = ig

    if cover_file:
        embed["image"] = {"url": "attachment://cover.jpg"}

    content = f"{role_ping.strip()} New clip just dropped! 🚀".strip() if role_ping.strip() else "New clip just dropped! 🚀"
    payload = {
        "username": "ClipForge",
        "content": content,
        "embeds": [embed],
    }
    return _post_discord_webhook(
        webhook_url,
        payload,
        attachment_path=cover_file,
        attachment_name="cover.jpg",
    )


def send_discord_going_live(
    webhook_url: str,
    *,
    stream_url: str,
    stream_title: str = "LIVE Valorant Ranked Grind!",
    custom_message: str = "",
    role_ping: str = "",
    obs_frame_path: Path | None = None,
) -> dict[str, Any]:
    """Post a rich 'Going Live Now!' alert embed to Discord with optional live OBS preview."""
    clean_url = stream_url.strip()
    low_url = clean_url.lower()
    if "kick.com" in low_url:
        platform_name = "Kick"
        badge = "🟢"
        color = 0x53FC18  # Kick Brand Green
    elif "youtube.com" in low_url or "youtu.be" in low_url:
        platform_name = "YouTube"
        badge = "🔴"
        color = 0xFF2E43  # YouTube Crimson
    else:
        platform_name = "Stream"
        badge = "🔴"
        color = 0xFF2E43

    msg = custom_message.strip() or f"We're LIVE on {platform_name}! Jump in chat and type `!clip` on crazy plays!"
    embed: dict[str, Any] = {
        "title": f"{badge} LIVE NOW: {stream_title.strip() or 'Valorant Stream'}",
        "url": clean_url,
        "description": f"{msg}\n\n🎥 **[Watch Stream Live on {platform_name}]({clean_url})**",
        "color": color,
        "fields": [
            {"name": "💬 Chat Command", "value": f"Type `!clip` in {platform_name} chat to save highlights!", "inline": False},
        ],
        "footer": {"text": f"ClipForge Live Alert • {platform_name}"},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if obs_frame_path and obs_frame_path.exists():
        embed["image"] = {"url": "attachment://live_preview.jpg"}

    content = f"{role_ping.strip()} {badge} We're LIVE now on {platform_name}!".strip() if role_ping.strip() else f"{badge} We're LIVE now on {platform_name}!"
    payload = {
        "username": "ClipForge Live",
        "content": content,
        "embeds": [embed],
    }
    return _post_discord_webhook(
        webhook_url,
        payload,
        attachment_path=obs_frame_path,
        attachment_name="live_preview.jpg",
    )


def test_discord_webhook(webhook_url: str) -> dict[str, Any]:
    """Send a quick confirmation embed to verify a Discord Webhook URL."""
    payload = {
        "username": "ClipForge",
        "embeds": [
            {
                "title": "✅ ClipForge Discord Webhook Connected!",
                "description": (
                    "Auto-Drop for published **YouTube Shorts** & **Instagram Reels** "
                    "plus **Going Live** stream alerts are ready to roll."
                ),
                "color": 0x10B981,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        ],
    }
    return _post_discord_webhook(webhook_url, payload)
