"""Automated tests for animated ASS caption generation & Windows FFmpeg burn-in."""

from __future__ import annotations

from pathlib import Path

from app.models import CaptionSegment, CaptionStyle, LayoutPreset
from app.pipeline.captions import generate_ass_subtitles, hex_to_ass_color
from app.pipeline.renderer import (
    generate_synthetic_valorant_clip,
    probe_media,
    render_vertical_clip,
)


def test_hex_to_ass_color() -> None:
    assert hex_to_ass_color("#FFE600") == "&H0000E6FF"
    assert hex_to_ass_color("#FF4655") == "&H005546FF"


def test_ass_generation_and_windows_ffmpeg_burn_in(tmp_path: Path) -> None:
    raw = generate_synthetic_valorant_clip(tmp_path / "src.mp4", duration_sec=4.0)
    segments = [
        CaptionSegment(start=0.5, end=1.8, text="WATCH THIS ONE TAP"),
        CaptionSegment(start=1.9, end=3.6, text="FOUR K CLUTCH INSANE!"),
    ]
    ass_file = generate_ass_subtitles(
        segments,
        tmp_path / "captions" / "clip_test.ass",
        style=CaptionStyle(words_per_line=3, uppercase=True),
        trim_offset_sec=0.2,
        clip_duration_sec=3.5,
    )

    assert ass_file.exists()
    text = ass_file.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in text
    assert "PlayResY: 1920" in text
    assert "WATCH" in text
    assert "CLUTCH" in text

    preset = LayoutPreset(
        id=1,
        name="Caption Test",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    out = render_vertical_clip(
        raw,
        tmp_path / "captioned_9x16.mp4",
        preset,
        start_sec=0.2,
        end_sec=3.5,
        ass_path=ass_file,
    )
    info = probe_media(out)
    assert info.width == 1080
    assert info.height == 1920
    assert info.has_audio is True
