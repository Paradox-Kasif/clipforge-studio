"""Tests for YouTube !clip parsing, cooldowns, hype spike bursts, and FFmpeg audio peak detection."""

from __future__ import annotations

from pathlib import Path

from app.pipeline.hype_audio import detect_audio_hype_peaks
from app.pipeline.renderer import generate_synthetic_valorant_clip
from app.triggers.youtube_chat import ChatAnalyzer, extract_youtube_video_id


def test_extract_youtube_video_id() -> None:
    assert extract_youtube_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_video_id("https://youtube.com/live/AbCdEf12345?feature=share") == "AbCdEf12345"
    assert extract_youtube_video_id("https://youtu.be/XyZ98765432") == "XyZ98765432"
    assert extract_youtube_video_id("1234567890A") == "1234567890A"


def test_chat_clip_command_and_cooldowns() -> None:
    analyzer = ChatAnalyzer(
        commands=["!clip", "!clutch"],
        global_cooldown_sec=30.0,
        user_cooldown_sec=60.0,
        spike_enabled=False,
    )

    evt1 = analyzer.process_message("PlayerOne", "!clip insane ace on Ascent", now=100.0)
    assert evt1 is not None
    assert evt1.trigger_source == "chat_clip"
    assert evt1.triggered_by == "PlayerOne"
    assert "insane ace" in evt1.note

    # Global cooldown blocks another user within 30s
    evt2 = analyzer.process_message("PlayerTwo", "!clip omg", now=115.0)
    assert evt2 is None

    # After 30s, PlayerTwo can trigger, while PlayerOne is still in 60s user cooldown
    evt3 = analyzer.process_message("PlayerOne", "!clip again", now=140.0)
    assert evt3 is None

    evt4 = analyzer.process_message("PlayerTwo", "!clutch 1v3", now=141.0)
    assert evt4 is not None
    assert evt4.triggered_by == "PlayerTwo"


def test_chat_hype_spike_detection() -> None:
    analyzer = ChatAnalyzer(
        global_cooldown_sec=30.0,
        spike_enabled=True,
        spike_min_messages=6,
        spike_multiplier=2.5,
    )
    # Seed calm baseline
    analyzer.process_message("v0", "nice round", now=10.0)
    analyzer.process_message("v1", "gg", now=21.0)

    # Burst of hype messages in 3 seconds
    triggered = None
    hype_msgs = ["INSANE", "ACEEE!!", "OMG CLUTCH", "WHAT A SHOT", "SHEESH", "GOAT W", "CLUTCH!!"]
    for i, msg in enumerate(hype_msgs):
        evt = analyzer.process_message(f"viewer{i}", msg, now=60.0 + i * 0.4)
        if evt:
            triggered = evt
            break

    assert triggered is not None
    assert triggered.trigger_source == "chat_spike"


def test_audio_hype_peak_scanner(tmp_path: Path) -> None:
    # Synthetic clip puts loud tone between t=4.0s and t=7.0s (midpoint ~5.5s)
    vid = generate_synthetic_valorant_clip(tmp_path / "audio_test.mp4", duration_sec=10.0)
    peaks = detect_audio_hype_peaks(vid, max_peaks=2, window_sec=4.0, min_separation_sec=4.0)
    assert len(peaks) >= 1
    top = peaks[0]
    assert 3.5 <= top.peak_sec <= 7.5
    assert top.score >= 60.0
