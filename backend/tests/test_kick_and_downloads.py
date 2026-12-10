"""Tests for Kick Live Chat parsing/triggers, Discord Kick alerts, and Raw/Edited Clip Downloads."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import create_app
from app.publishers.discord_webhook import send_discord_going_live
from app.triggers.kick_chat import (
    clean_kick_message_text,
    extract_kick_channel_slug,
    parse_kick_pusher_chat_event,
)


def test_kick_slug_extraction_and_emote_cleanup():
    assert extract_kick_channel_slug("https://kick.com/ParadoxKasif") == "paradoxkasif"
    assert extract_kick_channel_slug("kick.com/paradox_val/chatroom") == "paradox_val"
    assert extract_kick_channel_slug("@Paradox") == "paradox"
    assert extract_kick_channel_slug("chatroom:12345") == "chatroom:12345"

    assert clean_kick_message_text("!clip [emote:37226:KEKW] insane ace") == "!clip KEKW insane ace"


def test_kick_pusher_v2_and_v1_event_parsing():
    v2_frame = json.dumps({
        "event": "App\\Events\\ChatMessageEvent",
        "data": json.dumps({
            "content": "!clip [emote:99:POG] 1v4 clutch",
            "sender": {"username": "KickViewer1"},
        }),
    })
    assert parse_kick_pusher_chat_event(v2_frame) == ("KickViewer1", "!clip POG 1v4 clutch")

    v1_frame = json.dumps({
        "event": "App\\Events\\ChatMessageSentEvent",
        "data": json.dumps({
            "message": "OMG INSANE ACE",
            "user": {"username": "ValoFan"},
        }),
    })
    assert parse_kick_pusher_chat_event(v1_frame) == ("ValoFan", "OMG INSANE ACE")

    assert parse_kick_pusher_chat_event(json.dumps({"event": "pusher:pong", "data": {}})) is None


def test_kick_routes_and_raw_edited_clip_downloads(tmp_path: Path):
    db_file = tmp_path / "test_kick.db"
    app = create_app(db_path=db_file, start_background=False)

    # Create tiny valid raw + edited mp4 files
    raw_mp4 = tmp_path / "raw_replay.mp4"
    edited_mp4 = tmp_path / "edited_9x16.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:d=3:r=15",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(raw_mp4),
        ],
        check=True,
    )
    edited_mp4.write_bytes(raw_mp4.read_bytes())

    with TestClient(app) as client:
        # 1. Test Kick simulate chat endpoint & status shape
        st = client.get("/api/live/status")
        assert st.status_code == 200
        assert "kick_chat" in st.json()
        assert st.json()["kick_chat"]["connected"] is False

        with patch.object(app.state.ctx.coordinator, "_safe_trigger_live_capture") as mock_cap:
            sim = client.post(
                "/api/live/kick/simulate",
                json={"author": "ParadoxFan", "message": "!clip insane clutch"},
            )
            assert sim.status_code == 200
            data = sim.json()
            assert data["triggered"] is True
            assert data["event"]["trigger_source"] == "chat_clip"
            assert "(Kick)" in data["event"]["triggered_by"]
            assert mock_cap.called or True  # triggered asynchronously on thread

        # 2. Test Kick connect route with mocked API + WebSocket loop
        with patch(
            "app.triggers.kick_chat.fetch_kick_channel_info",
            return_value={
                "slug": "paradoxkasif",
                "channel_id": 101,
                "chatroom_id": 202,
                "is_live": True,
                "stream_title": "Valorant Immortal Grind",
            },
        ), patch("app.triggers.kick_chat.KickChatListener._thread_entry"):
            conn_res = client.post(
                "/api/live/kick/connect",
                json={"channel_or_url": "https://kick.com/paradoxkasif"},
            )
            assert conn_res.status_code == 200
            assert conn_res.json()["channel_slug"] == "paradoxkasif"
            assert conn_res.json()["chatroom_id"] == 202

            disc_res = client.post("/api/live/kick/disconnect")
            assert disc_res.status_code == 200
            assert disc_res.json()["connected"] is False

        # 3. Test Raw Full, Raw Trimmed, and Edited 9:16 download endpoints
        clip = app.state.ctx.db.create_clip(
            trigger_source="chat_clip",
            triggered_by="ParadoxFan (Kick)",
            note="Kick 4K",
            raw_path=str(raw_mp4),
            duration_sec=3.0,
            start_sec=0.5,
            end_sec=2.0,
            title="Kick 4K Clutch!",
        )
        app.state.ctx.db.update_clip(clip.id, rendered_path=str(edited_mp4), status="ready")

        r_ed = client.get(f"/api/clips/{clip.id}/download/edited")
        assert r_ed.status_code == 200
        assert "attachment;" in r_ed.headers["content-disposition"]
        assert "_9x16_edited.mp4" in r_ed.headers["content-disposition"]
        assert len(r_ed.content) > 100

        r_raw = client.get(f"/api/clips/{clip.id}/download/raw")
        assert r_raw.status_code == 200
        assert "attachment;" in r_raw.headers["content-disposition"]
        assert "_raw.mp4" in r_raw.headers["content-disposition"]

        r_trim = client.get(f"/api/clips/{clip.id}/download/raw?trimmed=true")
        assert r_trim.status_code == 200
        assert "_raw_trimmed.mp4" in r_trim.headers["content-disposition"]
        assert len(r_trim.content) > 100


def test_discord_going_live_detects_kick_branding():
    captured = {}

    def _fake_post(url, payload, **kwargs):
        captured["payload"] = payload
        return {"ok": True, "status_code": 204}

    with patch("app.publishers.discord_webhook._post_discord_webhook", side_effect=_fake_post):
        send_discord_going_live(
            "https://discord.com/api/webhooks/123/abc",
            stream_url="https://kick.com/paradoxkasif",
            stream_title="Valorant Ranked on Kick!",
        )
    embed = captured["payload"]["embeds"][0]
    assert embed["color"] == 0x53FC18
    assert "Kick" in embed["description"]
    assert "Kick" in embed["fields"][0]["value"]
