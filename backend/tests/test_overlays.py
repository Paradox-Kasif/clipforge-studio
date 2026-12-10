"""Tests for custom image/logo & copyright text overlays, asset upload routes, and FFmpeg rendering."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.models import LayoutPreset, VideoOverlayItem
from app.pipeline import overlays as overlays_mod
from app.pipeline.overlays import prepare_video_overlays, save_overlay_asset
from app.pipeline.renderer import build_filter_complex, render_vertical_clip


def _make_sample_png_bytes() -> bytes:
    im = Image.new("RGBA", (180, 90), (0, 0, 0, 0))
    for x in range(10, 170):
        for y in range(10, 80):
            im.putpixel((x, y), (214, 40, 57, 255))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_prepare_image_and_copyright_text_overlays_and_render(tmp_path: Path):
    assets_dir = tmp_path / "overlay_assets"
    assets_dir.mkdir(parents=True)

    with patch.object(overlays_mod, "get_overlay_assets_dir", return_value=assets_dir):
        saved = save_overlay_asset("brand_logo.png", _make_sample_png_bytes())
        assert saved["width"] == 180 and saved["height"] == 90

        items = [
            VideoOverlayItem(
                id="ov_logo",
                kind="image",
                label="Brand Logo",
                asset_filename=saved["filename"],
                x=0.72,
                y=0.04,
                scale=0.22,
                opacity=0.85,
            ),
            VideoOverlayItem(
                id="ov_copy",
                kind="text",
                label="Copyright",
                text="© @paradox.kasif",
                x=0.04,
                y=0.04,
                scale=0.16,
                opacity=0.9,
                start_sec=0.2,
                end_sec=1.8,
                color="#FFFFFF",
            ),
            VideoOverlayItem(
                id="ov_disabled",
                kind="text",
                text="Should Not Render",
                enabled=False,
            ),
        ]

        prepared = prepare_video_overlays(items, clip_duration_sec=2.0, out_dir=tmp_path / "prep")
        assert len(prepared) == 2
        assert prepared[0].path.exists() and prepared[0].start is None
        assert prepared[1].path.exists() and prepared[1].start == 0.2 and prepared[1].end == 1.8

        preset = LayoutPreset(id=1, name="t", created_at="", updated_at="")
        fc, label = build_filter_complex(
            preset,
            1920,
            1080,
            ass_filename="caps.ass",
            custom_overlays=[(1, prepared[0]), (2, prepared[1])],
        )
        assert "[with_ass][ov0]overlay=" in fc
        assert "enable='between(t,0.200,1.800)'" in fc
        assert label == "vout"

        # Verify actual FFmpeg render succeeds with both image + copyright overlays
        src_mp4 = tmp_path / "src.mp4"
        out_mp4 = tmp_path / "out_9x16.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=0x162032:s=1280x720:d=2:r=24",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src_mp4),
            ],
            check=True,
        )
        render_vertical_clip(
            src_mp4,
            out_mp4,
            preset,
            start_sec=0.0,
            end_sec=2.0,
            custom_overlays=prepared,
            preferred_encoder="libx264",
            output_fps=24,
        )
        assert out_mp4.exists() and out_mp4.stat().st_size > 10_000


def test_overlay_api_upload_defaults_and_clip_persistence(tmp_path: Path):
    assets_dir = tmp_path / "overlay_assets"
    assets_dir.mkdir(parents=True)
    db_file = tmp_path / "ov_api.db"

    with patch.object(overlays_mod, "get_overlay_assets_dir", return_value=assets_dir):
        app = create_app(db_path=db_file, start_background=False)
        with TestClient(app) as client:
            # Upload brand logo
            up = client.post(
                "/api/settings/overlays/upload",
                files={"file": ("paradox_logo.png", _make_sample_png_bytes(), "image/png")},
            )
            assert up.status_code == 200
            asset = up.json()["asset"]
            assert asset["filename"].endswith(".png")

            # Serve uploaded file
            img_res = client.get(asset["url"])
            assert img_res.status_code == 200
            assert img_res.headers["content-type"] == "image/png"

            # Save global default brand overlay
            default_ov = {
                "id": "ov_brand",
                "kind": "text",
                "label": "Copyright",
                "text": "© @paradox.kasif",
                "x": 0.04,
                "y": 0.04,
                "scale": 0.16,
                "opacity": 0.85,
                "color": "#FFFFFF",
                "enabled": True,
            }
            put_res = client.put("/api/settings/overlays/defaults", json={"overlays": [default_ov]})
            assert put_res.status_code == 200 and put_res.json()["count"] == 1

            # New clips automatically inherit default brand overlays!
            clip = app.state.ctx.db.create_clip(
                trigger_source="manual",
                raw_path=str(tmp_path / "dummy.mp4"),
                duration_sec=10.0,
                start_sec=0.0,
                end_sec=10.0,
                title="Branded Clip",
            )
            assert len(clip.overlays) == 1
            assert clip.overlays[0].text == "© @paradox.kasif"

            # Per-clip PATCH adds an image overlay cleanly
            img_ov = {
                "id": "ov_img1",
                "kind": "image",
                "label": "Paradox Logo",
                "asset_filename": asset["filename"],
                "text": "",
                "x": 0.72,
                "y": 0.04,
                "scale": 0.22,
                "opacity": 0.9,
                "color": "#FFFFFF",
                "enabled": True,
            }
            patch_res = client.patch(
                f"/api/clips/{clip.id}",
                json={"overlays": [default_ov, img_ov]},
            )
            assert patch_res.status_code == 200
            assert len(patch_res.json()["overlays"]) == 2

            # Delete asset
            del_res = client.delete(f"/api/settings/overlays/file/{asset['filename']}")
            assert del_res.status_code == 200 and del_res.json()["deleted"] is True
