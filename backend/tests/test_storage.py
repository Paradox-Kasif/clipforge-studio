"""Tests for Local Storage & OBS Replay Buffer Cleanup Manager endpoints."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import create_app
from app.routes import storage as storage_mod


def test_storage_summary_temp_raw_published_and_replay_cleanup(tmp_path: Path):
    raw_dir = tmp_path / "raw"
    rend_dir = tmp_path / "rendered"
    temp_dir = tmp_path / "temp"
    thumbs_dir = tmp_path / "thumbs"
    caps_dir = tmp_path / "captions"
    frames_dir = tmp_path / "frames"
    replay_dir = tmp_path / "obs_replays"
    for d in (raw_dir, rend_dir, temp_dir, thumbs_dir, caps_dir, frames_dir, replay_dir):
        d.mkdir(parents=True)

    # Create sample files
    raw1 = raw_dir / "clip1_raw.mp4"
    ed1 = rend_dir / "clip1_9x16.mp4"
    raw1.write_bytes(b"R" * (2 * 1024 * 1024))  # 2 MB
    ed1.write_bytes(b"E" * (512 * 1024))        # 0.5 MB

    pub_raw = replay_dir / "Replay_2026_published.mkv"
    pub_ed = rend_dir / "clip2_9x16.mp4"
    pub_raw.write_bytes(b"P" * (3 * 1024 * 1024))
    pub_ed.write_bytes(b"E" * (512 * 1024))

    unused_replay = replay_dir / "Replay_2026_unused.mkv"
    unused_replay.write_bytes(b"U" * (1024 * 1024))
    outside_secret = tmp_path / "outside.mkv"
    outside_secret.write_bytes(b"KEEP_ME")

    (temp_dir / "proxy.mp4").write_bytes(b"T" * (1024 * 1024))
    orphan = rend_dir / "orphan_old.mp4"
    orphan.write_bytes(b"O" * (256 * 1024))

    db_file = tmp_path / "storage_test.db"
    with patch.multiple(
        storage_mod,
        RAW_CLIPS_DIR=raw_dir,
        RENDERED_CLIPS_DIR=rend_dir,
        TEMP_DIR=temp_dir,
        THUMBS_DIR=thumbs_dir,
        CAPTIONS_DIR=caps_dir,
        FRAMES_DIR=frames_dir,
    ):
        app = create_app(db_path=db_file, start_background=False)
        with TestClient(app) as client:
            app.state.ctx.db.update_settings({"obs_replay_dir": str(replay_dir)})

            c1 = app.state.ctx.db.create_clip(
                trigger_source="manual", raw_path=str(raw1), duration_sec=20, start_sec=0, end_sec=20, title="Ready Clip"
            )
            app.state.ctx.db.update_clip(c1.id, rendered_path=str(ed1), status="ready")

            c2 = app.state.ctx.db.create_clip(
                trigger_source="chat_clip", raw_path=str(pub_raw), duration_sec=20, start_sec=0, end_sec=20, title="Published Clip"
            )
            app.state.ctx.db.update_clip(
                c2.id, rendered_path=str(pub_ed), status="published", youtube_status="published", youtube_url="https://youtu.be/abc"
            )

            # 1. Summary reflects sizes, orphans, published, and replay in-use flags
            s = client.get("/api/storage/summary").json()
            assert s["categories"]["temp_cache"]["files"] == 1
            assert s["categories"]["orphans"]["files"] == 1
            assert s["published_clips"]["count"] == 1
            assert s["reclaimable_raw"]["count"] == 2
            assert s["replay_dir"]["total_files"] == 2
            assert s["replay_dir"]["unused_files"] == 1

            # 2. Clear temp cache
            r_tmp = client.post("/api/storage/cleanup/temp").json()
            assert r_tmp["deleted_files"] == 1 and r_tmp["freed_mb"] >= 0.9

            # 3. Clean orphans
            r_orp = client.post("/api/storage/cleanup/orphans").json()
            assert r_orp["deleted_files"] == 1 and not orphan.exists()

            # 4. Delete selected replay file + verify path traversal is blocked!
            r_rep = client.post(
                "/api/storage/replays/delete",
                json={"filenames": ["Replay_2026_unused.mkv", "../outside.mkv"]},
            ).json()
            assert r_rep["deleted_files"] == 1
            assert not unused_replay.exists()
            assert outside_secret.exists()  # path traversal safely blocked!
            assert "../outside.mkv" in r_rep["skipped"]

            # 5. Dispose raw keep edited for clip #1
            r_raw = client.post(
                "/api/storage/cleanup/raw-keep-edited",
                json={"clip_ids": [c1.id], "include_external_raw": True},
            ).json()
            assert r_raw["deleted_files"] == 1
            assert not raw1.exists() and ed1.exists()

            # 6. Dispose published media_only (frees files, keeps clip history & YouTube link)
            r_pub = client.post(
                "/api/storage/cleanup/published",
                json={"mode": "media_only", "include_external_raw": True},
            ).json()
            assert r_pub["affected_clips"] == 1
            assert not pub_raw.exists() and not pub_ed.exists()
            still_c2 = app.state.ctx.db.get_clip(c2.id)
            assert still_c2 is not None and still_c2.youtube_url == "https://youtu.be/abc"
            assert still_c2.rendered_path is None

            # 7. Per-clip single dispose (delete full record)
            r_disp = client.post(
                f"/api/storage/clips/{c1.id}/dispose",
                json={"target": "record"},
            ).json()
            assert r_disp["deleted_files"] == 1 and not ed1.exists()
            assert app.state.ctx.db.get_clip(c1.id) is None
