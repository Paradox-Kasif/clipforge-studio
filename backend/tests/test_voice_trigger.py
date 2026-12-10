"""Automated tests for local Voice Clipping ('Clip That') trigger service & API routes."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import create_app
from app.triggers.voice_listener import (
    VoiceClipService,
    list_input_microphones,
    match_voice_phrase,
    parse_voice_phrases,
)


def test_voice_phrase_matching_and_variants() -> None:
    phrases = parse_voice_phrases("clip that, clip it, clipforge, bhai save karo")

    assert match_voice_phrase("BRO INSANE SHOT CLIP THAT!!", phrases) == "clip that"
    assert match_voice_phrase("yo clipped that!", phrases) == "clip that"
    assert match_voice_phrase("clip dat bro", phrases) == "clip that"
    assert match_voice_phrase("oh my god clipped it", phrases) == "clip it"
    assert match_voice_phrase("Clip Forge save", phrases) == "clipforge"
    assert match_voice_phrase("arey bhai save karo jaldi", phrases) == "bhai save karo"

    # Must not false-trigger on partial words or unrelated callouts
    assert match_voice_phrase("grab a paperclip from the desk", phrases) is None
    assert match_voice_phrase("rotate A heaven one low", phrases) is None


def test_voice_service_cooldown_and_status() -> None:
    fired: list[tuple[str, str]] = []
    svc = VoiceClipService(on_trigger=lambda p, txt: fired.append((p, txt)))
    svc.configure(
        enabled=False,
        phrases=["clip that", "clip it"],
        cooldown_sec=20.0,
    )

    # First shout triggers immediately
    r1 = svc.simulate_phrase("Bro clip that!", now_mono=100.0)
    assert r1["triggered"] is True
    assert r1["matched_phrase"] == "clip that"
    assert len(fired) == 1

    # Immediate repeat shout within cooldown is blocked
    r2 = svc.simulate_phrase("Clip that again!", now_mono=105.0)
    assert r2["triggered"] is False
    assert r2["cooldown_blocked"] is True
    assert len(fired) == 1

    # Shout after cooldown fires cleanly
    r3 = svc.simulate_phrase("Clip it!", now_mono=125.0)
    assert r3["triggered"] is True
    assert r3["matched_phrase"] == "clip it"
    assert len(fired) == 2

    st = svc.get_status()
    assert st["trigger_count"] == 2
    assert st["last_triggered_phrase"] == "clip it"
    assert st["last_heard"] == "Clip it!"


def test_voice_api_routes_toggle_devices_and_simulate(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "voice_api.db", start_background=False)

    with TestClient(app) as client:
        # Live status includes voice telemetry (default OFF)
        st = client.get("/api/live/status")
        assert st.status_code == 200
        assert "voice" in st.json()
        assert st.json()["voice"]["enabled"] is False

        # Devices endpoint returns a valid list
        devs = client.get("/api/live/voice/devices")
        assert devs.status_code == 200
        assert isinstance(devs.json(), list)

        # Toggle ON & OFF with mocked sounddevice + Whisper model so CI/tests never grab hardware
        fake_stream = MagicMock()
        with (
            patch("sounddevice.InputStream", return_value=fake_stream),
            patch("app.triggers.voice_listener._get_voice_whisper_model", return_value=MagicMock()),
        ):
            r_on = client.post("/api/live/voice/toggle", json={"enabled": True})
            assert r_on.status_code == 200
            assert r_on.json()["enabled"] is True
            assert r_on.json()["listening"] is True

            # Persisted in settings
            s = client.get("/api/settings").json()["settings"]
            assert s["voice_clip_enabled"] is True

            # Simulate phrase via API (mock live capture so OBS isn't needed)
            with patch.object(app.state.ctx.coordinator, "_safe_trigger_live_capture") as mock_cap:
                r_sim = client.post(
                    "/api/live/voice/simulate",
                    json={"text": "Whoa 4K clutch, clip that!"},
                )
                assert r_sim.status_code == 200
                assert r_sim.json()["triggered"] is True
                assert r_sim.json()["matched_phrase"] == "clip that"

            r_off = client.post("/api/live/voice/toggle", json={"enabled": False})
            assert r_off.status_code == 200
            assert r_off.json()["enabled"] is False
            assert r_off.json()["listening"] is False

            s2 = client.get("/api/settings").json()["settings"]
            assert s2["voice_clip_enabled"] is False
