"""Automated tests for v3 Virality Pack: Hook Banners, Reaction Zoom, Auto-Ducked BGM, Drip Scheduler & Discord Webhooks."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import create_app
from app.models import (
    AutoScheduleAllRequest,
    CaptionSegment,
    CaptionStyle,
    CaptionWord,
    LayoutPreset,
    NormalizedRect,
    ScheduleClipRequest,
)
from app.pipeline.bgm_engine import BGM_DIR, list_available_bgm_tracks, resolve_bgm_path
from app.pipeline.captions import generate_ass_subtitles
from app.pipeline.intro_sfx import ensure_intro_sfx_wav
from app.pipeline.renderer import generate_synthetic_valorant_clip, probe_media, render_vertical_clip
from app.pipeline.scheduler import DripSchedulerService, compute_next_peak_slot
from app.publishers.discord_webhook import (
    send_discord_clip_drop,
    send_discord_going_live,
    test_discord_webhook as verify_discord_webhook,
)
from app.ws_manager import EventHub


def _make_preset(template_type: str = "split_stacked") -> LayoutPreset:
    return LayoutPreset(
        id=1,
        name=f"Test {template_type}",
        template_type=template_type,  # type: ignore
        facecam_rect=NormalizedRect(x=0.015, y=0.68, w=0.24, h=0.28),
        gameplay_rect=NormalizedRect(x=0.22, y=0.0, w=0.56, h=1.0),
        killfeed_enabled=True,
        killfeed_rect=NormalizedRect(x=0.74, y=0.04, w=0.25, h=0.22),
        facecam_ratio=0.32,
        pip_position="top_center",
        pip_scale=0.34,
        is_default=True,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def test_bgm_engine_synthesizes_all_builtin_tracks() -> None:
    tracks = list_available_bgm_tracks()
    ids = {t["id"] for t in tracks}
    assert {"phonk_pulse", "cyber_tension", "chill_hype", "none"}.issubset(ids)

    assert resolve_bgm_path("none") is None
    for tid in ("phonk_pulse", "cyber_tension", "chill_hype"):
        wav_path = resolve_bgm_path(tid)
        assert wav_path is not None and wav_path.exists()
        assert wav_path.stat().st_size > 100_000


def test_hook_banner_ass_with_and_without_speech(tmp_path: Path) -> None:
    style = CaptionStyle()

    # Hook banner only (no speech segments)
    ass_only_hook = tmp_path / "hook_only.ass"
    out1 = generate_ass_subtitles(
        [],
        ass_only_hook,
        style=style,
        hook_banner_text="WAIT FOR THE 1v4 CLUTCH",
        hook_banner_duration_sec=2.5,
    )
    assert out1.exists()
    content1 = out1.read_text(encoding="utf-8")
    assert "Style: HookBanner," in content1
    assert "WAIT FOR THE 1V4 CLUTCH" in content1

    # Hook banner + speech segments
    ass_both = tmp_path / "hook_and_speech.ass"
    segs = [
        CaptionSegment(
            start=1.0,
            end=2.5,
            text="Bhai insane clutch",
            words=[
                CaptionWord(word="Bhai", start=1.0, end=1.4),
                CaptionWord(word="insane", start=1.4, end=1.9),
                CaptionWord(word="clutch", start=1.9, end=2.5),
            ],
        )
    ]
    out2 = generate_ass_subtitles(
        segs,
        ass_both,
        style=style,
        trim_offset_sec=0.0,
        hook_banner_text="BHAI 1v4 CLUTCH?!",
        hook_banner_duration_sec=2.5,
    )
    content2 = out2.read_text(encoding="utf-8")
    assert "HookBanner" in content2
    assert "BHAI 1V4 CLUTCH?!" in content2
    assert "INSANE" in content2


@pytest.mark.parametrize("template_type", ["split_stacked", "fullscreen_pip"])
def test_full_virality_render_nvenc_hook_zoom_sfx_ducked_bgm(
    tmp_path: Path,
    template_type: str,
) -> None:
    src = tmp_path / "synth_valorant.mp4"
    generate_synthetic_valorant_clip(src, duration_sec=5.0)

    ass_path = tmp_path / "virality.ass"
    generate_ass_subtitles(
        [CaptionSegment(start=1.0, end=3.2, text="Bhai kya shot maara!")],
        ass_path,
        style=CaptionStyle(),
        hook_banner_text="WAIT FOR THE 1v4 CLUTCH",
        hook_banner_duration_sec=2.5,
    )
    sfx_path = ensure_intro_sfx_wav("esports_whoosh_pop")
    bgm_path = resolve_bgm_path("phonk_pulse")
    assert sfx_path is not None and bgm_path is not None

    out_mp4 = tmp_path / f"viral_{template_type}.mp4"
    rendered = render_vertical_clip(
        src,
        out_mp4,
        _make_preset(template_type),
        start_sec=0.2,
        end_sec=4.6,
        ass_path=ass_path,
        intro_effect_style="zoom_flash",
        intro_sfx_path=sfx_path,
        reaction_peak_rel_sec=2.3,
        bgm_path=bgm_path,
        bgm_volume=0.18,
        preferred_encoder="h264_nvenc",
        output_fps=60,
    )

    assert rendered.exists()
    info = probe_media(rendered)
    assert info.width == 1080
    assert info.height == 1920
    assert info.has_audio is True
    assert info.video_codec == "h264"
    assert 3.8 <= info.duration_sec <= 5.0


def test_peak_slot_scheduler_spacing_and_drip_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "sched.db")
    db.update_settings(
        {
            "scheduler_timezone": "Asia/Kolkata",
            "scheduler_peak_slots": "12:30,18:30,21:30",
            "scheduler_min_gap_hours": 3,
            "scheduler_use_youtube_native_publish_at": True,
            "discord_webhook_url": "https://discord.com/api/webhooks/123456/abcdef",
            "discord_auto_drop_enabled": True,
        }
    )
    settings = db.get_effective_settings()

    # Anchor time: 2026-12-10 10:00 IST == 04:30 UTC
    now_utc = datetime(2026, 12, 10, 4, 30, tzinfo=timezone.utc)

    # Create 2 rendered fake clips
    fake_mp4 = tmp_path / "clip.mp4"
    fake_mp4.write_bytes(b"fake_mp4_bytes")
    c1 = db.create_clip(trigger_source="manual", raw_path=str(fake_mp4), title="Insane 1v4 Clutch")
    c1 = db.update_clip(c1.id, rendered_path=str(fake_mp4), status="ready", hype_score=95)
    c2 = db.create_clip(trigger_source="manual", raw_path=str(fake_mp4), title="Clean 3K Spray")
    c2 = db.update_clip(c2.id, rendered_path=str(fake_mp4), status="ready", hype_score=82)
    assert c1 and c2

    # Slot 1 -> 12:30 PM IST
    s1_utc, s1_loc = compute_next_peak_slot(db, settings, "instagram", now_utc=now_utc)
    assert (s1_loc.hour, s1_loc.minute) == (12, 30)

    db.create_scheduled_post(
        clip_id=c1.id,
        platform="instagram",
        scheduled_for_utc=s1_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        scheduled_for_local=s1_loc.strftime("%Y-%m-%d %I:%M %p"),
    )

    # Slot 2 -> 18:30 (6:30 PM IST)
    s2_utc, s2_loc = compute_next_peak_slot(db, settings, "instagram", now_utc=now_utc)
    assert (s2_loc.hour, s2_loc.minute) == (18, 30)

    db.create_scheduled_post(
        clip_id=c2.id,
        platform="instagram",
        scheduled_for_utc=s2_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        scheduled_for_local=s2_loc.strftime("%Y-%m-%d %I:%M %p"),
    )

    # Slot 3 -> 21:30 (9:30 PM IST)
    s3_utc, s3_loc = compute_next_peak_slot(db, settings, "instagram", now_utc=now_utc)
    assert (s3_loc.hour, s3_loc.minute) == (21, 30)

    # Test DripSchedulerService native YouTube publishAt + Instagram due execution + Discord drop
    hub = EventHub()
    stager = MagicMock()
    svc = DripSchedulerService(db=db, hub=hub, stager=stager)

    with patch("app.pipeline.scheduler.upload_youtube_short") as mock_yt:
        mock_yt.return_value = {
            "video_id": "yt123",
            "url": "https://youtube.com/shorts/yt123",
        }
        scheduled = svc.auto_schedule_all_ready(
            AutoScheduleAllRequest(platforms=["youtube"], privacy_status="public", max_clips=5)
        )
        assert len(scheduled) == 2
        assert scheduled[0].clip_id == c1.id  # highest hype first!
        assert scheduled[0].youtube_native_scheduled is True
        assert mock_yt.call_count == 2
        assert mock_yt.call_args.kwargs["publish_at_iso"] is not None

    # Now advance time past slot 1 (12:30 IST = 07:00 UTC) and process due Instagram post!
    due_time = datetime(2026, 12, 10, 7, 5, tzinfo=timezone.utc)
    with (
        patch("app.pipeline.scheduler.publish_instagram_reel") as mock_ig,
        patch("app.pipeline.scheduler.send_discord_clip_drop") as mock_disc,
    ):
        mock_ig.return_value = {
            "media_id": "ig999",
            "url": "https://www.instagram.com/reel/abc/",
        }
        processed = svc.process_due_posts(now_utc=due_time)
        assert len(processed) == 1
        assert processed[0].platform == "instagram"
        assert processed[0].status == "published"
        assert mock_ig.call_count == 1
        assert mock_disc.call_count == 1


def test_discord_webhook_drop_live_and_test(tmp_path: Path) -> None:
    db = Database(tmp_path / "disc.db")
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    clip = db.create_clip(
        trigger_source="chat_clip",
        triggered_by="ViewerYT",
        raw_path=str(tmp_path / "raw.mp4"),
        title="BHAI 1v4 CLUTCH!",
    )
    clip = db.update_clip(
        clip.id,
        hype_score=96,
        caption_hook="WAIT FOR THE FINAL SHOT",
        ai_cover_path=str(cover),
        hashtags=["valorant", "shorts"],
    )
    assert clip is not None

    # Invalid URL rejected cleanly
    with pytest.raises(ValueError, match="Invalid Discord Webhook URL"):
        verify_discord_webhook("https://example.com/not-discord")

    mock_resp = MagicMock()
    mock_resp.status_code = 204
    mock_resp.text = ""

    with patch("app.publishers.discord_webhook.httpx.Client") as mock_client_cls:
        client_inst = mock_client_cls.return_value.__enter__.return_value
        client_inst.post.return_value = mock_resp

        res_drop = send_discord_clip_drop(
            "https://discord.com/api/webhooks/111/222",
            clip,
            youtube_url="https://youtube.com/shorts/xyz",
            role_ping="@everyone",
        )
        assert res_drop["ok"] is True
        # Should use multipart upload with cover.jpg attached
        call_kwargs = client_inst.post.call_args.kwargs
        assert "files" in call_kwargs
        assert "cover.jpg" in call_kwargs["files"]["files[0]"][0]
        assert "BHAI 1v4 CLUTCH!" in call_kwargs["data"]["payload_json"]
        assert "@everyone" in call_kwargs["data"]["payload_json"]

        res_live = send_discord_going_live(
            "https://discord.com/api/webhooks/111/222",
            stream_url="https://youtube.com/watch?v=dQw4w9WgXcQ",
            stream_title="Immortal Grind LIVE!",
            obs_frame_path=cover,
        )
        assert res_live["ok"] is True
        live_kwargs = client_inst.post.call_args.kwargs
        assert "live_preview.jpg" in live_kwargs["files"]["files[0]"][0]
        assert "Immortal Grind LIVE!" in live_kwargs["data"]["payload_json"]


def test_v3_fastapi_routes_scheduler_bgm_discord(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "api_v3.db", start_background=False)
    custom_uploaded: Path | None = None

    with TestClient(app) as client:
        # 1. Scheduler GET returns next_slots + config
        r_sched = client.get("/api/scheduler")
        assert r_sched.status_code == 200
        body = r_sched.json()
        assert "next_slots" in body
        assert "youtube" in body["next_slots"]
        assert "instagram" in body["next_slots"]
        assert body["config"]["timezone"] == "Asia/Kolkata"

        # 2. BGM list + custom upload + audio preview endpoints
        r_bgm = client.get("/api/settings/bgm")
        assert r_bgm.status_code == 200
        assert any(t["id"] == "phonk_pulse" for t in r_bgm.json()["tracks"])

        r_sfx_prev = client.get("/api/settings/sfx/esports_whoosh_pop/preview")
        assert r_sfx_prev.status_code == 200
        assert r_sfx_prev.headers["content-type"].startswith("audio/wav")
        assert len(r_sfx_prev.content) > 10_000

        assert client.get("/api/settings/sfx/none/preview").status_code == 404

        r_bgm_prev = client.get("/api/settings/bgm/preview?track_id=phonk_pulse")
        assert r_bgm_prev.status_code == 200
        assert r_bgm_prev.headers["content-type"].startswith("audio/wav")
        assert len(r_bgm_prev.content) > 100_000

        assert client.get("/api/settings/bgm/preview?track_id=none").status_code == 404

        r_up = client.post(
            "/api/settings/bgm/upload",
            files={"file": ("pytest_temp_beat.wav", b"RIFF0000WAVEfmt ", "audio/wav")},
        )
        assert r_up.status_code == 200
        tid = r_up.json()["track_id"]
        assert tid == "custom:custom_pytest_temp_beat.wav"
        custom_uploaded = BGM_DIR / "custom_pytest_temp_beat.wav"
        assert custom_uploaded.exists()

        r_custom_prev = client.get(f"/api/settings/bgm/preview?track_id={tid}")
        assert r_custom_prev.status_code == 200
        assert r_custom_prev.content == b"RIFF0000WAVEfmt "

        # 3. Discord settings + test + going-live endpoints
        client.patch(
            "/api/settings",
            json={
                "updates": {
                    "discord_webhook_url": "https://discord.com/api/webhooks/999/testtoken",
                    "discord_role_ping": "@everyone",
                }
            },
        )
        with (
            patch("app.routes.settings.test_discord_webhook", return_value={"ok": True, "status_code": 204}),
            patch("app.routes.settings.send_discord_going_live", return_value={"ok": True, "status_code": 204}),
        ):
            rt = client.post("/api/settings/discord/test", json={})
            assert rt.status_code == 200
            assert rt.json()["ok"] is True

            rl = client.post(
                "/api/settings/discord/going-live",
                json={
                    "stream_url": "https://youtube.com/watch?v=abc12345678",
                    "stream_title": "Valorant Live Test",
                    "attach_obs_frame": False,
                },
            )
            assert rl.status_code == 200
            assert rl.json()["ok"] is True

        # 4. Schedule & delete via API
        fake_mp4 = tmp_path / "demo_ready.mp4"
        fake_mp4.write_bytes(b"mp4")
        ctx = app.state.ctx
        clip = ctx.db.create_clip(trigger_source="manual", raw_path=str(fake_mp4), title="Route Sched Clip")
        ctx.db.update_clip(clip.id, rendered_path=str(fake_mp4), status="ready")

        rs = client.post(
            "/api/scheduler/schedule",
            json={"clip_id": clip.id, "platforms": ["instagram"]},
        )
        assert rs.status_code == 200
        post_id = rs.json()["scheduled"][0]["id"]

        rd = client.delete(f"/api/scheduler/{post_id}")
        assert rd.status_code == 200
        assert rd.json()["deleted"] is True

        # 5. Per-clip effect switches persist via PATCH and override global defaults in worker
        synth_mp4 = tmp_path / "toggle_clip.mp4"
        generate_synthetic_valorant_clip(synth_mp4, duration_sec=4.0)
        c_tog = ctx.db.create_clip(trigger_source="manual", raw_path=str(synth_mp4), title="Toggle Test")
        assert c_tog.reaction_zoom_enabled is True
        assert c_tog.bgm_enabled is True

        r_patch = client.patch(
            f"/api/clips/{c_tog.id}",
            json={
                "reaction_zoom_enabled": False,
                "hook_banner_enabled": False,
                "intro_effect_enabled": False,
                "intro_sfx_enabled": False,
                "bgm_enabled": False,
                "captions_enabled": False,
                "bgm_track": "chill_hype",
                "start_sec": 0.0,
                "end_sec": 3.5,
            },
        )
        assert r_patch.status_code == 200
        patched = r_patch.json()
        assert patched["reaction_zoom_enabled"] is False
        assert patched["hook_banner_enabled"] is False
        assert patched["intro_effect_enabled"] is False
        assert patched["intro_sfx_enabled"] is False
        assert patched["bgm_enabled"] is False
        assert patched["bgm_track"] == "chill_hype"

        with (
            patch("app.pipeline.worker.render_vertical_clip") as mock_render,
            patch("app.pipeline.worker.extract_thumbnail"),
        ):
            mock_render.return_value = tmp_path / "out.mp4"
            ctx.worker._process_clip(c_tog.id, render_only=True)
            assert mock_render.call_count == 1
            kw = mock_render.call_args.kwargs
            assert kw["reaction_peak_rel_sec"] is None
            assert kw["intro_effect_style"] == "none"
            assert kw["intro_sfx_path"] is None
            assert kw["bgm_path"] is None
            assert kw["ass_path"] is None

    if custom_uploaded and custom_uploaded.exists():
        custom_uploaded.unlink(missing_ok=True)
