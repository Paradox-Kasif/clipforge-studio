"""End-to-end tests for Intro/Outro Audio Uploads, Video Transitions, Dual Hotkeys, Replay Buffer Controls, and Custom 9:16 Cover Uploads."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.db import Database
from app.main import create_app
from app.models import LayoutPreset, NormalizedRect
from app.pipeline.intro_sfx import (
    INTRO_SFX_PRESETS,
    OUTRO_AUDIO_PRESETS,
    delete_custom_intro_audio,
    delete_custom_outro_audio,
    list_intro_audio_tracks,
    list_outro_audio_tracks,
    resolve_intro_audio_path,
    resolve_outro_audio_path,
)
from app.pipeline.renderer import (
    INTRO_TRANSITIONS,
    OUTRO_TRANSITIONS,
    generate_synthetic_valorant_clip,
    probe_media,
    render_vertical_clip,
)
from app.triggers.coordinator import TriggerCoordinator
from app.triggers.hotkey_listener import HotkeyService, normalize_hotkey_combo
from app.triggers.obs_client import OBSController
from app.ws_manager import EventHub


def _make_preset() -> LayoutPreset:
    return LayoutPreset(
        id=1,
        name="Test Split",
        template_type="split_stacked",
        facecam_rect=NormalizedRect(x=0.015, y=0.68, w=0.24, h=0.28),
        gameplay_rect=NormalizedRect(x=0.22, y=0.0, w=0.56, h=1.0),
        killfeed_enabled=False,
        killfeed_rect=None,
        facecam_ratio=0.32,
        pip_position="top_center",
        pip_scale=0.34,
        is_default=True,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def _make_wav_bytes(duration_sec: float = 0.6, freq: float = 440.0) -> bytes:
    sr = 48000
    n = int(sr * duration_sec)
    t = np.linspace(0.0, duration_sec, n, endpoint=False)
    sig = (np.sin(2.0 * np.pi * freq * t) * 0.4 * 32767.0).astype(np.int16)
    interleaved = np.empty(n * 2, dtype=np.int16)
    interleaved[0::2] = sig
    interleaved[1::2] = sig
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(interleaved.tobytes())
    return buf.getvalue()


def _make_png_bytes(width: int = 1600, height: int = 900, color=(255, 70, 85)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_intro_and_outro_builtin_audio_synthesis() -> None:
    intro_ids = {t["id"] for t in list_intro_audio_tracks()}
    assert set(INTRO_SFX_PRESETS.keys()).issubset(intro_ids)
    assert resolve_intro_audio_path("none") is None
    for pid in INTRO_SFX_PRESETS:
        if pid == "none":
            continue
        p = resolve_intro_audio_path(pid)
        assert p is not None and p.is_file() and p.stat().st_size > 10_000

    outro_ids = {t["id"] for t in list_outro_audio_tracks()}
    assert set(OUTRO_AUDIO_PRESETS.keys()).issubset(outro_ids)
    assert resolve_outro_audio_path("none") is None
    for pid in OUTRO_AUDIO_PRESETS:
        if pid == "none":
            continue
        p = resolve_outro_audio_path(pid)
        assert p is not None and p.is_file() and p.stat().st_size > 10_000


@pytest.mark.parametrize(
    "intro_style,outro_style",
    [
        ("zoom_out_drop", "fade_black"),
        ("fade_white", "fade_white"),
        ("blur_snap", "zoom_fade_black"),
        ("glitch_rgb", "blur_fade"),
        ("slide_up", "glitch_out"),
        ("whip_pan_left", "cinema_bars_close"),
        ("cinema_bars", "none"),
    ],
)
def test_expanded_transitions_and_intro_outro_audio_render(
    tmp_path: Path,
    intro_style: str,
    outro_style: str,
) -> None:
    src = tmp_path / "src.mp4"
    generate_synthetic_valorant_clip(src, duration_sec=3.0)
    out = tmp_path / f"out_{intro_style}_{outro_style}.mp4"
    intro_wav = resolve_intro_audio_path("hype_riser")
    outro_wav = resolve_outro_audio_path("hype_sting_out")

    render_vertical_clip(
        src,
        out,
        _make_preset(),
        start_sec=0.0,
        end_sec=3.0,
        intro_effect_style=intro_style,
        outro_effect_style=outro_style,
        intro_sfx_path=intro_wav,
        intro_audio_duration_sec=1.5,
        outro_audio_path=outro_wav,
        outro_audio_duration_sec=1.5,
        preferred_encoder="libx264",
        output_fps=30,
    )
    info = probe_media(out)
    assert info.width == 1080
    assert info.height == 1920
    assert info.has_audio is True
    assert 2.5 <= info.duration_sec <= 3.5


def test_hotkey_normalization_and_collision_detection() -> None:
    assert normalize_hotkey_combo("Ctrl+Alt+F9") == "<ctrl>+<alt>+<f9>"
    assert normalize_hotkey_combo("<alt>+<ctrl>+R") == "<ctrl>+<alt>+r"
    assert normalize_hotkey_combo("Shift+F10") == "<shift>+<f10>"
    with pytest.raises(ValueError):
        normalize_hotkey_combo("")
    with pytest.raises(ValueError):
        normalize_hotkey_combo("Ctrl+Alt")
    with pytest.raises(ValueError):
        normalize_hotkey_combo("Ctrl+A+B")

    svc = HotkeyService(on_trigger=lambda: None, on_raw_replay=lambda: None)
    with patch("pynput.keyboard.GlobalHotKeys") as mock_ghk:
        mock_inst = MagicMock()
        mock_ghk.return_value = mock_inst
        st = svc.configure(
            auto_clip_enabled=True,
            auto_clip_combo="Ctrl+Alt+F9",
            raw_replay_enabled=True,
            raw_replay_combo="Alt+Ctrl+F9",
        )
        assert st["enabled"] is True
        assert st["raw_replay_enabled"] is False
        assert st["raw_replay_last_error"] is not None

        st2 = svc.configure(
            auto_clip_enabled=True,
            auto_clip_combo="Ctrl+Alt+F9",
            raw_replay_enabled=True,
            raw_replay_combo="Ctrl+Shift+F10",
        )
        assert st2["enabled"] is True
        assert st2["raw_replay_enabled"] is True
        assert st2["raw_replay_last_error"] is None
        assert st2["raw_replay_combo"] == "<ctrl>+<shift>+<f10>"
        svc.stop()


def test_raw_replay_separated_from_auto_clip_and_capture_window(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "test.db")
    db.update_settings({"default_clip_duration_sec": 5, "obs_replay_buffer_duration_sec": 120})
    hub = EventHub()
    enqueued: list[int] = []

    coord = TriggerCoordinator(db=db, hub=hub, enqueue_clip=enqueued.append)
    try:
        raw_obs_file = tmp_path / "Replay_2026-12-11.mp4"
        generate_synthetic_valorant_clip(raw_obs_file, duration_sec=8.0)

        # 1. Raw Replay save MUST bypass auto-clipping completely (0 clips created, 0 enqueued)
        with patch.object(coord.obs, "save_replay_buffer_raw", return_value=raw_obs_file):
            res = coord.trigger_raw_replay_save(triggered_by="Raw Replay Hotkey")
            assert res["filename"] == raw_obs_file.name
            assert res["duration_sec"] >= 7.5
            assert db.list_clips() == []
            assert enqueued == []
            live = coord.get_live_status()
            assert live["last_raw_replay"]["filename"] == raw_obs_file.name

        # 2. Live Auto-Clip capture MUST apply trailing capture_duration_sec window (last 5s of 8s replay)
        copied_raw = tmp_path / "managed_raw.mp4"
        copied_raw.write_bytes(raw_obs_file.read_bytes())
        with patch.object(coord.obs, "save_replay_and_wait", return_value=copied_raw):
            clip = coord.trigger_live_capture(
                trigger_source="hotkey",
                triggered_by="Streamer Hotkey",
                note="Window test",
            )
            assert clip.start_sec == pytest.approx(3.0, abs=0.4)
            assert clip.end_sec == pytest.approx(8.0, abs=0.4)
            assert enqueued == [clip.id]
    finally:
        coord.shutdown()


def test_obs_set_replay_buffer_duration_syncs_and_restarts() -> None:
    obs = OBSController()
    fake_req = MagicMock()
    fake_req.get_replay_buffer_status.side_effect = [
        MagicMock(output_active=True),
        MagicMock(output_active=False),
    ]
    fake_req.get_profile_parameter.return_value = MagicMock(parameter_value="90")
    obs._connected = True
    obs._req_client = fake_req

    res = obs.set_replay_buffer_duration(90, restart_if_active=True)
    assert res["applied_to_obs"] is True
    assert res["restarted_buffer"] is True
    assert res["duration_sec"] == 90
    fake_req.set_profile_parameter.assert_any_call("SimpleOutput", "RecRBTime", "90")
    fake_req.set_profile_parameter.assert_any_call("AdvOut", "RecRBTime", "90")
    fake_req.stop_replay_buffer.assert_called_once()
    fake_req.start_replay_buffer.assert_called_once()


def test_api_audio_uploads_transitions_hotkeys_replay_config_and_custom_covers(tmp_path: Path) -> None:
    app = create_app()
    with TestClient(app) as client:
        orig_settings = app.state.ctx.db.get_effective_settings().model_dump()
        try:
            # 1. Transitions endpoint
            tr_res = client.get("/api/settings/transitions")
            assert tr_res.status_code == 200
            tr_data = tr_res.json()
            assert len(tr_data["intro"]) == len(INTRO_TRANSITIONS)
            assert len(tr_data["outro"]) == len(OUTRO_TRANSITIONS)

            # 2. Upload, preview, and delete custom Intro & Outro audio
            wav_bytes = _make_wav_bytes(0.5)
            up_in = client.post(
                "/api/settings/audio/intro/upload",
                files={"file": ("pytest_intro_test.wav", wav_bytes, "audio/wav")},
            )
            assert up_in.status_code == 200
            intro_id = up_in.json()["track_id"]
            assert intro_id == "custom:custom_pytest_intro_test.wav"
            prev_in = client.get(f"/api/settings/audio/intro/preview?track_id={intro_id}")
            assert prev_in.status_code == 200
            assert len(prev_in.content) > 1000
            del_in = client.delete("/api/settings/audio/intro/custom_pytest_intro_test.wav")
            assert del_in.status_code == 200
            delete_custom_intro_audio("custom_pytest_intro_test.wav")

            up_out = client.post(
                "/api/settings/audio/outro/upload",
                files={"file": ("pytest_outro_test.wav", wav_bytes, "audio/wav")},
            )
            assert up_out.status_code == 200
            outro_id = up_out.json()["track_id"]
            assert outro_id == "custom:custom_pytest_outro_test.wav"
            prev_out = client.get(f"/api/settings/audio/outro/preview?track_id={outro_id}")
            assert prev_out.status_code == 200
            del_out = client.delete("/api/settings/audio/outro/custom_pytest_outro_test.wav")
            assert del_out.status_code == 200
            delete_custom_outro_audio("custom_pytest_outro_test.wav")

            # Reject invalid extension
            bad_up = client.post(
                "/api/settings/audio/outro/upload",
                files={"file": ("bad.txt", b"hello", "text/plain")},
            )
            assert bad_up.status_code == 400

            # 3. Hotkey conflict validation via PATCH /api/settings
            conflict_res = client.patch(
                "/api/settings",
                json={
                    "updates": {
                        "hotkey_enabled": True,
                        "hotkey_combo": "Ctrl+Alt+F9",
                        "raw_replay_hotkey_enabled": True,
                        "raw_replay_hotkey_combo": "Alt+Ctrl+F9",
                    }
                },
            )
            assert conflict_res.status_code == 400

            # 4. Replay buffer & capture duration config endpoint
            rb_res = client.post(
                "/api/live/obs/replay/config",
                json={
                    "replay_buffer_duration_sec": 180,
                    "capture_duration_sec": 30,
                    "apply_to_obs": True,
                },
            )
            assert rb_res.status_code == 200
            assert rb_res.json()["replay_buffer_duration_sec"] == 180
            assert rb_res.json()["capture_duration_sec"] == 30

            # 5. Custom 9:16 Cover upload (clip endpoint + studio endpoint)
            clip = app.state.ctx.db.create_clip(
                trigger_source="manual",
                raw_path=str(tmp_path / "dummy.mp4"),
                title="Cover Upload Test",
            )
            try:
                png_bytes = _make_png_bytes(1600, 900)
                cov_res = client.post(
                    f"/api/clips/{clip.id}/upload-cover?fit_mode=contain_blur",
                    files={"file": ("my_cover.png", png_bytes, "image/png")},
                )
                assert cov_res.status_code == 200
                updated = cov_res.json()
                assert updated["use_ai_cover"] is True
                assert updated["ai_cover_path"]
                with Image.open(updated["ai_cover_path"]) as im:
                    assert im.size == (1080, 1920)

                fetch_cov = client.get(f"/api/clips/{clip.id}/ai-cover")
                assert fetch_cov.status_code == 200

                # Remove cover
                rm_cov = client.delete(f"/api/clips/{clip.id}/cover")
                assert rm_cov.status_code == 200
                assert rm_cov.json()["ai_cover_path"] is None

                # Studio upload & apply to clip
                st_cov = client.post(
                    f"/api/thumbnails/upload-cover?fit_mode=cover&clip_id={clip.id}&hook_text=MY+CUSTOM",
                    files={"file": ("vertical_art.png", _make_png_bytes(900, 1600), "image/png")},
                )
                assert st_cov.status_code == 200
                thumb_rec = st_cov.json()
                assert thumb_rec["aspect_ratio"] == "9:16"
                assert thumb_rec["style_preset"] == "custom_upload"
                with Image.open(thumb_rec["output_path"]) as im2:
                    assert im2.size == (1080, 1920)
                # Cleanup studio thumb & clip
                client.delete(f"/api/thumbnails/{thumb_rec['id']}")
            finally:
                client.delete(f"/api/clips/{clip.id}")
        finally:
            app.state.ctx.db.update_settings(
                {
                    "obs_replay_buffer_duration_sec": orig_settings["obs_replay_buffer_duration_sec"],
                    "default_clip_duration_sec": orig_settings["default_clip_duration_sec"],
                    "intro_sfx_preset": orig_settings["intro_sfx_preset"],
                    "intro_sfx_enabled": orig_settings["intro_sfx_enabled"],
                    "outro_audio_track": orig_settings["outro_audio_track"],
                    "outro_audio_enabled": orig_settings["outro_audio_enabled"],
                }
            )
            app.state.ctx.coordinator.sync_settings_from_db()
