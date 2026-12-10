"""Automated tests for 9:16 FFmpeg NVENC vertical rendering across all templates."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.models import LayoutPreset, NormalizedRect
from app.pipeline.renderer import (
    extract_thumbnail,
    generate_synthetic_valorant_clip,
    probe_media,
    render_vertical_clip,
)


def _make_preset(template_type: str, killfeed: bool = True) -> LayoutPreset:
    return LayoutPreset(
        id=1,
        name=f"Test {template_type}",
        template_type=template_type,  # type: ignore
        facecam_rect=NormalizedRect(x=0.015, y=0.68, w=0.24, h=0.28),
        gameplay_rect=NormalizedRect(x=0.22, y=0.0, w=0.56, h=1.0),
        killfeed_enabled=killfeed,
        killfeed_rect=NormalizedRect(x=0.74, y=0.04, w=0.25, h=0.22) if killfeed else None,
        facecam_ratio=0.32,
        pip_position="top_center",
        pip_scale=0.34,
        is_default=True,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


@pytest.fixture(scope="module")
def synthetic_clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_dir = tmp_path_factory.mktemp("synth")
    clip_path = tmp_dir / "valorant_16x9.mp4"
    generate_synthetic_valorant_clip(clip_path, duration_sec=4.0)
    return clip_path


@pytest.mark.parametrize(
    "template_type,killfeed",
    [
        ("split_stacked", True),
        ("fullscreen_pip", True),
        ("blurred_backdrop", False),
    ],
)
def test_render_all_vertical_templates_nvenc(
    synthetic_clip: Path,
    tmp_path: Path,
    template_type: str,
    killfeed: bool,
) -> None:
    preset = _make_preset(template_type, killfeed=killfeed)
    out_mp4 = tmp_path / f"out_{template_type}.mp4"
    progress_vals: list[int] = []

    rendered = render_vertical_clip(
        synthetic_clip,
        out_mp4,
        preset,
        start_sec=0.5,
        end_sec=3.5,
        preferred_encoder="h264_nvenc",
        output_fps=60,
        on_progress=progress_vals.append,
    )

    assert rendered.exists()
    info = probe_media(rendered)
    assert info.width == 1080
    assert info.height == 1920
    assert info.has_audio is True
    assert info.video_codec == "h264"
    assert 2.4 <= info.duration_sec <= 3.6
    assert 100 in progress_vals

    thumb = extract_thumbnail(rendered, tmp_path / f"thumb_{template_type}.jpg", at_sec=1.0)
    assert thumb.exists() and thumb.stat().st_size > 1000
