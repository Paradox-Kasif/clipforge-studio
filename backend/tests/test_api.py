"""End-to-end FastAPI integration tests (presets, simulated clip pipeline, VOD scanner, settings)."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.pipeline.renderer import generate_synthetic_valorant_clip


def test_end_to_end_api_and_simulated_clip_pipeline(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "test_clipforge.db", start_background=True)
    with TestClient(app) as client:
        # 1. Health & Live Status
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        st = client.get("/api/live/status")
        assert st.status_code == 200
        assert "encoder" in st.json()

        # 2. Layout Presets seeded & editable
        presets = client.get("/api/layouts").json()
        assert len(presets) >= 3
        first_id = presets[0]["id"]
        upd = client.patch(
            f"/api/layouts/{first_id}",
            json={"name": "Custom Valorant Pro Split", "facecam_ratio": 0.34},
        )
        assert upd.status_code == 200
        assert upd.json()["name"] == "Custom Valorant Pro Split"

        # 3. Settings persist & apply live
        patch_res = client.patch(
            "/api/settings",
            json={"updates": {"clip_global_cooldown_sec": 25, "gemini_enabled": False}},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["settings"]["clip_global_cooldown_sec"] == 25

        # 4. Trigger Simulated Clip -> Background NVENC 9:16 Render + Captions + Thumbnail
        sim = client.post(
            "/api/live/simulate-clip",
            json={"note": "Integration Test 4K", "triggered_by": "Pytest"},
        )
        assert sim.status_code == 200
        clip_id = sim.json()["id"]

        # Poll until worker finishes rendering
        final_clip = None
        for _ in range(60):
            curr = client.get(f"/api/clips/{clip_id}").json()
            if curr["status"] in {"ready", "failed"}:
                final_clip = curr
                break
            time.sleep(0.5)

        assert final_clip is not None, "Clip worker timed out"
        assert final_clip["status"] == "ready", f"Clip failed: {final_clip.get('error_message')}"
        assert final_clip["rendered_path"] and Path(final_clip["rendered_path"]).exists()
        assert final_clip["thumbnail_path"] and Path(final_clip["thumbnail_path"]).exists()

        # 5. Stream rendered video & thumbnail endpoints
        vid_resp = client.get(f"/api/clips/{clip_id}/video")
        assert vid_resp.status_code == 200
        assert len(vid_resp.content) > 10_000

        thumb_resp = client.get(f"/api/clips/{clip_id}/thumbnail")
        assert thumb_resp.status_code == 200

        # 6. Local VOD Scanner end-to-end
        vod_file = generate_synthetic_valorant_clip(tmp_path / "mini_vod.mp4", duration_sec=8.0)
        scan = client.post(
            "/api/scanner/start",
            json={
                "source_type": "local_file",
                "source_path_or_url": str(vod_file),
                "max_candidates": 2,
                "clip_window_sec": 15,
                "verify_with_gemini": False,
            },
        )
        assert scan.status_code == 200
        job_id = scan.json()["id"]

        done_job = None
        for _ in range(30):
            j = client.get(f"/api/scanner/jobs/{job_id}").json()
            if j["status"] in {"completed", "failed"}:
                done_job = j
                break
            time.sleep(0.3)

        assert done_job is not None
        assert done_job["status"] == "completed"
        assert len(done_job["candidates"]) >= 1

        # Cleanup created test clip
        del_res = client.delete(f"/api/clips/{clip_id}")
        assert del_res.status_code == 200
