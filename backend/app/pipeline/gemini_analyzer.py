"""Gemini 4 Hydrogen multimodal Valorant highlight analyzer & structured transcriber."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from ..models import CaptionSegment

logger = logging.getLogger(__name__)

VALORANT_CLIP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_hype_moment": {"type": "boolean"},
        "hype_score": {"type": "integer"},
        "event_type": {
            "type": "string",
            "enum": [
                "ace",
                "quad_kill",
                "triple_kill",
                "clutch",
                "flick_shot",
                "funny_fail",
                "reaction",
                "other",
            ],
        },
        "valorant_tags": {"type": "array", "items": {"type": "string"}},
        "recommended_start_sec": {"type": "number"},
        "recommended_end_sec": {"type": "number"},
        "peak_moment_sec": {"type": "number"},
        "shorts_title": {"type": "string"},
        "caption_hook": {"type": "string"},
        "thumbnail_hook": {"type": "string"},
        "description": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": [
        "is_hype_moment",
        "hype_score",
        "event_type",
        "valorant_tags",
        "recommended_start_sec",
        "recommended_end_sec",
        "peak_moment_sec",
        "shorts_title",
        "caption_hook",
        "thumbnail_hook",
        "description",
        "hashtags",
        "summary",
    ],
}

TRANSCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "text": {"type": "string"},
                },
                "required": ["start", "end", "text"],
            },
        }
    },
    "required": ["segments"],
}


def _upload_and_wait(client: Any, media_path: Path, timeout_sec: float = 120.0) -> Any:
    uploaded = client.files.upload(file=str(media_path))
    deadline = time.monotonic() + timeout_sec
    while not uploaded.state or uploaded.state.name != "ACTIVE":
        if uploaded.state and uploaded.state.name == "FAILED":
            raise RuntimeError(f"Gemini file processing failed for {media_path.name}")
        if time.monotonic() > deadline:
            raise TimeoutError("Timed out waiting for Gemini file processing")
        time.sleep(2.5)
        uploaded = client.files.get(name=uploaded.name)
    return uploaded


def build_valorant_analysis_prompt(language_style: str = "hinglish_gaming") -> str:
    if language_style == "hinglish_gaming":
        style_block = (
            "LANGUAGE & VIBE (HINGLISH / INDIAN VALORANT GAMING):\n"
            "- Write viral, authentic Indian Valorant Hinglish (Latin script, natural mix of punchy Hindi + gaming English — NEVER stiff textbook Hindi).\n"
            "- Examples of great shorts_title: 'BHAI 1v4 CLUTCH ON ASCENT?! 💀', 'YE KYA FLICK MARA!! 🔥', 'LOBBY SHOCKED BY THIS ACE!'\n"
            "- thumbnail_hook MUST be strictly 2 to 4 ultra-punchy uppercase words for a thumbnail (e.g., 'BHAI 1v4?!', 'KYA FLICK THA!', 'INSANE ACE!', 'NO WAY BRO!').\n"
            "- Include both Indian and global Valorant hashtags such as #valorantindia, #valorantclips, #valorant, #shorts, #reels, #gamingindia.\n"
        )
    else:
        style_block = (
            "LANGUAGE & VIBE (GLOBAL GAMING ENGLISH):\n"
            "- Write crisp, punchy global Valorant esports titles & hooks in English.\n"
            "- thumbnail_hook MUST be strictly 2 to 4 ultra-punchy uppercase words (e.g., 'INSANE 1v4 CLUTCH', 'RADIANT ACE?!', 'UNREAL FLICK!').\n"
            "- Include strong Valorant hashtags (#valorant, #valorantclips, #shorts, #reels, #fps).\n"
        )

    return (
        "You are an elite esports video editor specializing in viral Valorant YouTube Shorts and Instagram Reels. "
        "Watch this gaming stream clip carefully (both gameplay/killfeed and streamer facecam reaction). "
        "Identify the most exciting moment (e.g., Ace, 4K, 3K, 1vX Clutch, insane flick headshot, or hilarious fail). "
        f"{style_block}"
        "Guidelines:\n"
        "1. Score hype_score from 0 to 100 (85+ for insane clutches/multi-kills).\n"
        "2. Pick recommended_start_sec (2-4s before the first kill/action) and recommended_end_sec (2-3s after the streamer finishes reacting). Target 15-55s total when possible.\n"
        "3. Pinpoint peak_moment_sec: the exact timestamp (between recommended_start_sec and recommended_end_sec) of the single most visually dramatic moment — such as the kill, headshot, killfeed pop, clutch win, or hilarious whiff — to use as the 9:16 cover frame.\n"
        "4. Write a punchy viral shorts_title (under 65 chars), a short 3-6 word caption_hook, a 2-4 word thumbnail_hook, an engaging description, and 5-8 hashtags.\n"
        "5. Add concise valorant_tags (e.g. '4K', 'CLUTCH', 'VANDAL', 'HEADSHOT', 'WHIFF')."
    )


def analyze_valorant_clip(
    video_path: str | Path,
    api_key: str,
    model: str = "gemini-4-hydrogen",
    language_style: str = "hinglish_gaming",
) -> dict[str, Any]:
    """
    Analyze a gameplay clip using Gemini 4 Hydrogen via the Interactions API.
    Returns structured hype score, Valorant event type, smart trim timestamps, and social metadata.
    """
    from google import genai  # type: ignore

    media_path = Path(video_path)
    client = genai.Client(
        api_key=api_key,
        http_options={
            "timeout": 45_000,
            "retry_options": {"attempts": 2, "initial_delay": 1.0, "max_delay": 5.0},
        },
    )
    uploaded = _upload_and_wait(client, media_path)

    try:
        prompt = build_valorant_analysis_prompt(language_style=language_style)
        interaction = client.interactions.create(
            model=model,
            input=[
                {
                    "type": "video",
                    "uri": uploaded.uri,
                    "mime_type": uploaded.mime_type or "video/mp4",
                },
                {"type": "text", "text": prompt},
            ],
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": VALORANT_CLIP_SCHEMA,
            },
        )
        raw_text = interaction.output_text or "{}"
        parsed = json.loads(raw_text)
        parsed["hype_score"] = max(0, min(100, int(parsed.get("hype_score", 70))))
        return parsed
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass


def transcribe_clip_with_gemini(
    video_path: str | Path,
    api_key: str,
    model: str = "gemini-4-hydrogen",
    language_style: str = "hinglish_gaming",
) -> list[CaptionSegment]:
    """Generate timestamped speech captions using Gemini multimodal audio understanding."""
    from google import genai  # type: ignore

    media_path = Path(video_path)
    client = genai.Client(
        api_key=api_key,
        http_options={
            "timeout": 45_000,
            "retry_options": {"attempts": 2, "initial_delay": 1.0, "max_delay": 5.0},
        },
    )
    uploaded = _upload_and_wait(client, media_path)

    try:
        lang_hint = (
            "Transcribe Hindi/Hinglish and English gaming comms naturally in crisp, punchy Roman/Latin Hinglish script "
            "(e.g., 'BHAI ONE TAP!', 'AREY CLUTCH HO GAYA!'). Never output Devanagari script."
            if language_style == "hinglish_gaming"
            else "Transcribe all spoken voice comms cleanly in English."
        )
        prompt = (
            "Transcribe all spoken streamer and teammate voice comms in this clip accurately "
            "into short punchy caption segments (2 to 6 words per segment) with precise start and end timestamps in seconds. "
            f"Skip silence or pure game gunfire without speech. {lang_hint}"
        )
        interaction = client.interactions.create(
            model=model,
            input=[
                {
                    "type": "video",
                    "uri": uploaded.uri,
                    "mime_type": uploaded.mime_type or "video/mp4",
                },
                {"type": "text", "text": prompt},
            ],
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": TRANSCRIPT_SCHEMA,
            },
        )
        parsed = json.loads(interaction.output_text or "{}")
        segments: list[CaptionSegment] = []
        for item in parsed.get("segments", []):
            txt = str(item.get("text", "")).strip()
            s = float(item.get("start", 0.0))
            e = float(item.get("end", s + 0.5))
            if txt and e > s:
                segments.append(CaptionSegment(start=round(s, 3), end=round(e, 3), text=txt))
        return segments
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass
