"""Automated tests for ClipForge v2: AI Viral Thumbnails, Reels cover_url, YT thumbnails.set & Hinglish mode."""

from __future__ import annotations

import base64
import sqlite3
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.models import LayoutPreset
from app.pipeline.captions import get_whisper_initial_prompt
from app.pipeline.gemini_analyzer import build_valorant_analysis_prompt
from app.pipeline.esports_compositor import (
    compose_pro_esports_thumbnail,
    generate_cloudflare_flux_backdrop,
)
from app.pipeline.renderer import generate_synthetic_valorant_clip, probe_media
from app.pipeline.thumbnail_generator import (
    extract_clip_reference_frames,
    generate_ai_thumbnail,
    generate_fallback_stylized_cover,
    refine_ai_thumbnail,
)
from app.publishers.instagram_reels import publish_instagram_reel
from app.publishers.media_stager import MediaStager
from app.publishers.youtube_shorts import upload_youtube_short


def test_v1_to_v2_sqlite_migration_preserves_data(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_v1.db"
    # Create an older v1 schema without v2 clip columns
    with sqlite3.connect(str(db_file)) as conn:
        conn.executescript(
            """
            CREATE TABLE layout_presets (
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
            CREATE TABLE clips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trigger_source TEXT NOT NULL,
                triggered_by TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                raw_path TEXT NOT NULL,
                rendered_path TEXT,
                thumbnail_path TEXT,
                status TEXT NOT NULL DEFAULT 'ready',
                progress INTEGER NOT NULL DEFAULT 100,
                error_message TEXT,
                duration_sec REAL NOT NULL DEFAULT 10.0,
                start_sec REAL NOT NULL DEFAULT 0.0,
                end_sec REAL NOT NULL DEFAULT 10.0,
                hype_score INTEGER NOT NULL DEFAULT 88,
                event_type TEXT NOT NULL DEFAULT 'clutch',
                valorant_tags_json TEXT NOT NULL DEFAULT '[]',
                title TEXT NOT NULL DEFAULT 'Legacy Clip',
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
                updated_at TEXT NOT NULL
            );
            CREATE TABLE app_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES ('obs_password', '"my_secret_obs_pw"', '2026-01-01T00:00:00Z');
            INSERT INTO clips (trigger_source, raw_path, title, created_at, updated_at)
            VALUES ('manual', 'C:\\raw.mp4', 'Legacy Clip', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
            """
        )

    db = Database(db_path=db_file)
    assert db.get_effective_settings().obs_password == "my_secret_obs_pw"
    clip = db.get_clip(1)
    assert clip is not None
    assert clip.title == "Legacy Clip"
    assert clip.use_ai_cover is True
    assert clip.ai_cover_path is None
    assert db.list_thumbnails() == []


def test_hinglish_prompts_and_whisper_seed() -> None:
    p_hinglish = build_valorant_analysis_prompt("hinglish_gaming")
    assert "HINGLISH" in p_hinglish.upper()
    assert "#valorantindia" in p_hinglish
    assert "thumbnail_hook" in p_hinglish

    p_global = build_valorant_analysis_prompt("global_english")
    assert "GLOBAL GAMING ENGLISH" in p_global.upper()

    w_hinglish = get_whisper_initial_prompt("hinglish_gaming")
    assert "bhai" in w_hinglish
    assert "Vandal" in w_hinglish


def test_reference_frame_extraction_and_local_covers(tmp_path: Path) -> None:
    raw = generate_synthetic_valorant_clip(tmp_path / "val.mp4", duration_sec=4.0)
    preset = LayoutPreset(
        id=1,
        name="Test Preset",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    gp, fc = extract_clip_reference_frames(raw, preset, at_sec=1.5, out_dir=tmp_path / "refs")
    assert gp.exists() and gp.stat().st_size > 2000
    assert fc is not None and fc.exists() and fc.stat().st_size > 500

    cover_9x16 = generate_fallback_stylized_cover(
        gameplay_frame_path=gp,
        facecam_frame_path=fc,
        output_path=tmp_path / "cover_9x16.jpg",
        hook_text="BHAI 1v4?!",
        aspect_ratio="9:16",
    )
    info_9x16 = probe_media(cover_9x16)
    assert info_9x16.width == 1080
    assert info_9x16.height == 1920

    thumb_16x9 = generate_fallback_stylized_cover(
        gameplay_frame_path=gp,
        facecam_frame_path=fc,
        output_path=tmp_path / "thumb_16x9.jpg",
        hook_text="RADIANT ACE!",
        aspect_ratio="16:9",
    )
    info_16x9 = probe_media(thumb_16x9)
    assert info_16x9.width == 1920
    assert info_16x9.height == 1080


def test_gemini_nano_banana_contract_and_refine(tmp_path: Path) -> None:
    fake_jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"
    gp = tmp_path / "gp.jpg"
    fc = tmp_path / "fc.jpg"
    gp.write_bytes(fake_jpeg)
    fc.write_bytes(fake_jpeg)

    fake_resp = types.SimpleNamespace(
        id="int_thumb_001",
        output_image=types.SimpleNamespace(data=base64.b64encode(fake_jpeg).decode("utf-8")),
    )
    fake_refine_resp = types.SimpleNamespace(
        id="int_thumb_002",
        output_image=types.SimpleNamespace(data=base64.b64encode(fake_jpeg).decode("utf-8")),
    )

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [fake_resp, fake_refine_resp]

    with patch("google.genai.Client", return_value=mock_client):
        out_path, int_id, prompt = generate_ai_thumbnail(
            gameplay_frame_path=gp,
            facecam_frame_path=fc,
            output_path=tmp_path / "ai_cover.jpg",
            hook_text="BHAI 1v4?!",
            aspect_ratio="9:16",
            style_preset="esports_crimson",
            language_style="hinglish_gaming",
            api_key="test_key",
            model="gemini-nano-banana-2.1",
        )
        assert out_path.exists()
        assert int_id == "int_thumb_001"
        assert "BHAI 1V4?!" in prompt

        first_call = mock_client.interactions.create.call_args_list[0].kwargs
        assert first_call["model"] == "gemini-nano-banana-2.1"
        assert first_call["response_format"]["aspect_ratio"] == "9:16"
        assert first_call["response_format"]["image_size"] == "2K"
        assert len(first_call["input"]) == 3  # text + gameplay + facecam

        refined_path, int_id_2 = refine_ai_thumbnail(
            previous_interaction_id=int_id,
            instruction="Make text yellow and zoom face closer",
            output_path=tmp_path / "ai_cover_refined.jpg",
            aspect_ratio="9:16",
            api_key="test_key",
            model="gemini-nano-banana-2.1",
        )
        assert refined_path.exists()
        assert int_id_2 == "int_thumb_002"
        second_call = mock_client.interactions.create.call_args_list[1].kwargs
        assert second_call["previous_interaction_id"] == "int_thumb_001"


def test_instagram_reels_stages_and_sends_cover_url(tmp_path: Path) -> None:
    vid = tmp_path / "reel.mp4"
    cov = tmp_path / "cover.jpg"
    vid.write_bytes(b"fake_mp4_bytes")
    cov.write_bytes(b"\xff\xd8\xff\xd9")

    stager = MediaStager()
    settings = Settings(
        instagram_user_id="17841401963450113",
        instagram_access_token="EAAG_TEST_TOKEN",
        instagram_staging_provider="custom_url",
        public_media_base_url="https://clips.example.com",
    )

    captured_post_data: list[dict] = []

    class FakeResp:
        def __init__(self, payload: dict) -> None:
            self.status_code = 200
            self._payload = payload
            self.text = str(payload)

        def json(self) -> dict:
            return self._payload

    class FakeHttpClient:
        def __init__(self, *a, **kw) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url: str, data: dict):
            captured_post_data.append({"url": url, "data": dict(data)})
            if url.endswith("/media"):
                return FakeResp({"id": "container_123"})
            return FakeResp({"id": "media_999"})

        def get(self, url: str, params: dict):
            if "container_123" in url:
                return FakeResp({"status_code": "FINISHED"})
            return FakeResp({"permalink": "https://www.instagram.com/reel/media_999/"})

    with patch("app.publishers.instagram_reels.httpx.Client", FakeHttpClient):
        res = publish_instagram_reel(
            video_path=vid,
            caption="BHAI 1v4 CLUTCH!",
            hashtags=["valorantindia", "reels"],
            settings=settings,
            stager=stager,
            cover_path=cov,
        )

    assert res["media_id"] == "media_999"
    assert res["cover_applied"] is True
    media_post = captured_post_data[0]["data"]
    assert media_post["video_url"].startswith("https://clips.example.com/api/public/media/")
    assert media_post["video_url"].endswith(".mp4")
    assert media_post["cover_url"].startswith("https://clips.example.com/api/public/media/")
    assert media_post["cover_url"].endswith(".jpg")


def test_youtube_shorts_waits_for_processing_then_sets_thumbnail(tmp_path: Path) -> None:
    vid = tmp_path / "short.mp4"
    thumb = tmp_path / "cover.jpg"
    vid.write_bytes(b"fake_mp4_bytes")
    thumb.write_bytes(b"\xff\xd8\xff\xd9")

    mock_yt = MagicMock()
    mock_insert = MagicMock()
    mock_insert.next_chunk.return_value = (None, {"id": "yt_vid_777"})
    mock_yt.videos.return_value.insert.return_value = mock_insert
    mock_yt.videos.return_value.list.return_value.execute.side_effect = [
        {"items": [{"processingDetails": {"processingStatus": "processing"}}]},
        {"items": [{"processingDetails": {"processingStatus": "succeeded"}}]},
    ]
    mock_yt.thumbnails.return_value.set.return_value.execute.return_value = {"items": []}

    with (
        patch("app.publishers.youtube_shorts._load_credentials", return_value=MagicMock()),
        patch("googleapiclient.discovery.build", return_value=mock_yt),
        patch("app.publishers.youtube_shorts.time.sleep", return_value=None),
    ):
        res = upload_youtube_short(
            video_path=vid,
            title="BHAI 4K CLUTCH!",
            description="Live Valorant clutch",
            hashtags=["valorantindia"],
            thumbnail_path=thumb,
        )

    assert res["video_id"] == "yt_vid_777"
    assert res["thumbnail_applied"] is True
    assert mock_yt.videos.return_value.list.return_value.execute.call_count == 2
    mock_yt.thumbnails.return_value.set.assert_called_once()


def test_thumbnail_studio_and_clip_cover_api_endpoints(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "v2_api.db", start_background=False)
    with TestClient(app) as client:
        # Styles endpoint
        styles = client.get("/api/thumbnails/styles").json()
        assert len(styles) == 4

        # Generate standalone 16:9 thumbnail via local fallback
        gen = client.post(
            "/api/thumbnails/generate",
            json={
                "source_type": "demo",
                "aspect_ratio": "16:9",
                "style_preset": "esports_crimson",
                "hook_text": "BHAI 1v4?!",
                "use_fallback_local": True,
            },
        )
        assert gen.status_code == 200
        thumb_id = gen.json()["id"]
        assert gen.json()["aspect_ratio"] == "16:9"

        # Serve generated image
        img_resp = client.get(f"/api/thumbnails/{thumb_id}/image")
        assert img_resp.status_code == 200
        assert img_resp.headers["content-type"].startswith("image/jpeg")

        # Verify public staged .jpg route
        token = app.state.ctx.stager.registry.register(Path(gen.json()["output_path"]))
        pub_resp = client.get(f"/api/public/media/{token}.jpg")
        assert pub_resp.status_code == 200
        assert pub_resp.headers["content-type"].startswith("image/jpeg")

        # Delete thumbnail cleanly
        del_resp = client.delete(f"/api/thumbnails/{thumb_id}")
        assert del_resp.status_code == 200


def test_pro_esports_compositor_16x9_and_9x16(tmp_path: Path) -> None:
    raw = generate_synthetic_valorant_clip(tmp_path / "val_pro.mp4", duration_sec=3.0)
    preset = LayoutPreset(
        id=1,
        name="Test Preset",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    gp, fc = extract_clip_reference_frames(raw, preset, at_sec=1.2, out_dir=tmp_path / "refs")

    out_16x9, eng1 = compose_pro_esports_thumbnail(
        gameplay_frame_path=gp,
        facecam_frame_path=fc,
        output_path=tmp_path / "pro_16x9.jpg",
        hook_text="BHAI 1v4?!",
        aspect_ratio="16:9",
        style_preset="esports_crimson",
        badge_text="4K CLUTCH",
        use_ai_cutout=False,
    )
    info16 = probe_media(out_16x9)
    assert info16.width == 1920 and info16.height == 1080
    assert "Pro Esports Compositor" in eng1

    out_9x16, _eng2 = compose_pro_esports_thumbnail(
        gameplay_frame_path=gp,
        facecam_frame_path=fc,
        output_path=tmp_path / "pro_9x16.jpg",
        hook_text="KYA FLICK THA!",
        aspect_ratio="9:16",
        style_preset="neon_hype",
        badge_text="ACE LIVE",
        use_ai_cutout=False,
    )
    info9 = probe_media(out_9x16)
    assert info9.width == 1080 and info9.height == 1920


def test_cloudflare_flux_backdrop_client_contract() -> None:
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 70, 85)).save(buf, format="JPEG")
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    class FakeResp:
        status_code = 200
        text = "ok"

        def json(self):
            return {"success": True, "result": {"image": b64}}

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers, json):
            assert "@cf/black-forest-labs/flux-1-schnell" in url
            assert headers["Authorization"] == "Bearer cf_tok"
            assert json["steps"] == 4
            return FakeResp()

    with patch("app.pipeline.esports_compositor.httpx.Client", FakeClient):
        img = generate_cloudflare_flux_backdrop(
            account_id="acc123",
            api_token="cf_tok",
            prompt="Valorant neon arena",
            aspect_ratio="16:9",
        )
    assert img.size == (64, 64)


def test_intro_sfx_zoom_render_and_ffmpeg_caption_decode(tmp_path: Path) -> None:
    from app.pipeline.captions import decode_audio_window_ffmpeg
    from app.pipeline.intro_sfx import ensure_intro_sfx_wav
    from app.pipeline.renderer import render_vertical_clip

    for sfx_name in ("esports_whoosh_pop", "sub_impact", "arcade_spark"):
        wav = ensure_intro_sfx_wav(sfx_name)
        assert wav is not None and wav.exists() and wav.stat().st_size > 10_000

    raw = generate_synthetic_valorant_clip(tmp_path / "hook_src.mp4", duration_sec=4.0)
    audio = decode_audio_window_ffmpeg(raw, start_sec=1.0, end_sec=3.0)
    assert 30_000 <= audio.size <= 34_000  # ~2s @ 16kHz float32

    preset = LayoutPreset(
        id=1,
        name="Hook Test",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    out = render_vertical_clip(
        raw,
        tmp_path / "hook_out.mp4",
        preset,
        start_sec=0.5,
        end_sec=3.5,
        intro_effect_style="zoom_flash",
        intro_sfx_path=ensure_intro_sfx_wav("esports_whoosh_pop"),
    )
    info = probe_media(out)
    assert info.width == 1080 and info.height == 1920
    assert info.has_audio is True


def test_clean_9x16_gameplay_only_cover_no_facecam(tmp_path: Path) -> None:
    raw = generate_synthetic_valorant_clip(tmp_path / "gp_only.mp4", duration_sec=4.0)
    preset = LayoutPreset(
        id=1,
        name="Gameplay Cover Test",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    gp, fc = extract_clip_reference_frames(
        raw, preset, at_sec=1.5, out_dir=tmp_path / "refs", crop_gameplay_only=True
    )
    assert gp.exists() and fc is None
    out_cover, eng = compose_pro_esports_thumbnail(
        gameplay_frame_path=gp,
        facecam_frame_path=None,
        output_path=tmp_path / "clean_9x16.jpg",
        hook_text="YE KYA WHIFF THA?!",
        aspect_ratio="9:16",
        style_preset="esports_crimson",
        badge_text="VALORANT",
        include_facecam=False,
    )
    assert "Gameplay Moment Cover" in eng
    info = probe_media(out_cover)
    assert info.width == 1080 and info.height == 1920
