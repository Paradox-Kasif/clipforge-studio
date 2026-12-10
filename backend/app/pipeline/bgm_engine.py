"""Copyright-free synthesized hype BGM loops & custom track manager for auto-ducked Shorts/Reels."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

from ..config import DATA_DIR

BGM_DIR = DATA_DIR / "assets" / "bgm"
SAMPLE_RATE = 48000

BUILTIN_BGM_TRACKS: dict[str, dict[str, str]] = {
    "phonk_pulse": {
        "label": "Valorant Phonk Pulse (128 BPM — Dark 808 + Crisp Hats)",
        "description": "High-energy dark phonk/trap groove tailored for clutches & multi-kills.",
    },
    "cyber_tension": {
        "label": "Cyber Clutch Tension (120 BPM — Pulsing Synth Bass)",
        "description": "Deep pulsing futuristic tension bed ideal for 1vX clutches.",
    },
    "chill_hype": {
        "label": "Smooth Trap Vibe (110 BPM — Warm Pad + Groove)",
        "description": "Clean chill gaming beat for funny whiffs, comms, and highlights.",
    },
    "none": {
        "label": "None (No Background Music)",
        "description": "Disable background music.",
    },
}


def _write_stereo_wav(path: Path, left: np.ndarray, right: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    scale = 0.85 / peak
    l16 = np.clip(left * scale, -1.0, 1.0)
    r16 = np.clip(right * scale, -1.0, 1.0)
    interleaved = np.empty(l16.size * 2, dtype=np.int16)
    interleaved[0::2] = (l16 * 32767.0).astype(np.int16)
    interleaved[1::2] = (r16 * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(interleaved.tobytes())
    return path


def _synth_phonk_pulse() -> tuple[np.ndarray, np.ndarray]:
    """Seamless 7.5s (16-beat @ 128 BPM) dark Valorant phonk/trap loop."""
    bpm = 128.0
    beat_sec = 60.0 / bpm
    total_beats = 16
    dur = beat_sec * total_beats
    n = int(round(SAMPLE_RATE * dur))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(101)

    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)

    # Dark minor bassline progression (D1 -> F1 -> C1 -> A#0)
    bass_notes = [36.71, 36.71, 43.65, 32.70]
    kick_steps = {0, 3, 6, 8, 10, 14}
    snare_steps = {4, 12}

    step_sec = beat_sec / 2.0  # 8th-note grid (32 steps)
    sos_hat = butter(4, [7000, 14000], btype="bandpass", fs=SAMPLE_RATE, output="sos")
    sos_snare = butter(4, [1200, 5500], btype="bandpass", fs=SAMPLE_RATE, output="sos")
    raw_noise = rng.standard_normal(n)
    hat_noise = sosfilt(sos_hat, raw_noise)
    snare_noise = sosfilt(sos_snare, rng.standard_normal(n))

    for bar in range(4):
        base_f = bass_notes[bar % len(bass_notes)]
        for sub in range(8):
            step_idx = bar * 8 + sub
            s_idx = int(step_idx * step_sec * SAMPLE_RATE)
            e_idx = min(n, s_idx + int(step_sec * 1.6 * SAMPLE_RATE))
            if s_idx >= n:
                continue
            lt = np.linspace(0.0, (e_idx - s_idx) / SAMPLE_RATE, e_idx - s_idx, endpoint=False)

            # Punchy 808 kick + bass sub
            if (step_idx % 16) in kick_steps:
                f_sweep = base_f + 105.0 * np.exp(-lt / 0.028)
                ph = 2.0 * np.pi * np.cumsum(f_sweep) / SAMPLE_RATE
                env = np.minimum(1.0, lt / 0.003) * np.exp(-lt / 0.22)
                k = np.tanh(np.sin(ph) * 1.55) * env * 0.72
                left[s_idx:e_idx] += k
                right[s_idx:e_idx] += k

            # Tight trap snare
            if (step_idx % 16) in snare_steps:
                sn_env = np.exp(-lt / 0.055)
                sn_tone = np.sin(2.0 * np.pi * 195.0 * lt) * np.exp(-lt / 0.025) * 0.25
                sn = (snare_noise[s_idx:e_idx] * 0.42 * sn_env) + sn_tone
                left[s_idx:e_idx] += sn * 0.65
                right[s_idx:e_idx] += sn * 0.65

            # Crisp 8th-note hi-hats with slight stereo swing
            h_len = min(e_idx - s_idx, int(0.045 * SAMPLE_RATE))
            ht = np.linspace(0.0, h_len / SAMPLE_RATE, h_len, endpoint=False)
            h_amp = 0.22 if sub % 2 == 0 else 0.12
            hat = hat_noise[s_idx : s_idx + h_len] * np.exp(-ht / 0.012) * h_amp
            left[s_idx : s_idx + h_len] += hat * (1.1 if sub % 2 == 0 else 0.85)
            right[s_idx : s_idx + h_len] += hat * (0.85 if sub % 2 == 0 else 1.1)

    # Dark atmospheric minor synth pad (D3 + F3 + A3)
    pad = (
        0.50 * np.sin(2.0 * np.pi * 146.83 * t)
        + 0.35 * np.sin(2.0 * np.pi * 174.61 * t + 0.4)
        + 0.25 * np.sin(2.0 * np.pi * 220.00 * t + 0.9)
    )
    pad_lfo = 0.65 + 0.35 * np.sin(2.0 * np.pi * (t / (beat_sec * 4.0)))
    sos_pad = butter(3, 950, btype="lowpass", fs=SAMPLE_RATE, output="sos")
    pad_f = sosfilt(sos_pad, pad) * pad_lfo * 0.24
    left += pad_f
    right += pad_f * 0.96

    return left, right


def _synth_cyber_tension() -> tuple[np.ndarray, np.ndarray]:
    """Seamless 8.0s (16-beat @ 120 BPM) pulsing cyber-tactical clutch loop."""
    bpm = 120.0
    beat_sec = 60.0 / bpm
    dur = beat_sec * 16
    n = int(round(SAMPLE_RATE * dur))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)

    # Pulsing 16th-note cyberpunk saw-bass (filtered warm)
    pulse_env = (np.exp(-((t % (beat_sec / 4.0)) / 0.065))) * 0.85 + 0.15
    bar_idx = np.floor(t / (beat_sec * 4.0)).astype(int) % 4
    freqs = np.array([55.0, 55.0, 65.41, 49.0])[bar_idx]
    ph = 2.0 * np.pi * np.cumsum(freqs) / SAMPLE_RATE
    raw_saw = (2.0 / np.pi) * np.arctan(np.tan(ph / 2.0))
    sos_lp = butter(4, 420, btype="lowpass", fs=SAMPLE_RATE, output="sos")
    bass = sosfilt(sos_lp, raw_saw) * pulse_env * 0.68

    # Subtle dark futuristic arpeggio plucks (A3, C4, E4, B3)
    arp_notes = np.array([220.0, 261.63, 329.63, 246.94, 220.0, 329.63, 392.0, 329.63])
    step_t = beat_sec / 2.0
    arp_idx = np.floor(t / step_t).astype(int) % len(arp_notes)
    arp_f = arp_notes[arp_idx]
    arp_ph = 2.0 * np.pi * np.cumsum(arp_f) / SAMPLE_RATE
    arp_env = np.exp(-((t % step_t) / 0.085))
    arp = np.sin(arp_ph) * arp_env * 0.22

    pan = 0.5 + 0.35 * np.sin(2.0 * np.pi * t / (beat_sec * 4.0))
    left = bass + arp * pan
    right = bass + arp * (1.0 - pan)
    return left, right


def _synth_chill_hype() -> tuple[np.ndarray, np.ndarray]:
    """Seamless 8.73s (16-beat @ 110 BPM) warm lo-fi/trap highlight beat."""
    bpm = 110.0
    beat_sec = 60.0 / bpm
    dur = beat_sec * 16
    n = int(round(SAMPLE_RATE * dur))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)

    # Warm Rhodes-like chord progression
    chords = [
        (196.00, 246.94, 293.66, 369.99),  # Gmaj7
        (164.81, 196.00, 246.94, 293.66),  # Em7
        (130.81, 164.81, 196.00, 246.94),  # Cmaj7
        (146.83, 185.00, 220.00, 261.63),  # D7
    ]
    bar_sec = beat_sec * 4.0
    pad = np.zeros(n, dtype=np.float64)
    for b_idx, freqs in enumerate(chords):
        s_i = int(b_idx * bar_sec * SAMPLE_RATE)
        e_i = min(n, int((b_idx + 1) * bar_sec * SAMPLE_RATE))
        lt = np.linspace(0.0, (e_i - s_i) / SAMPLE_RATE, e_i - s_i, endpoint=False)
        env = np.minimum(1.0, lt / 0.08) * np.exp(-lt / 2.2)
        sig = sum(np.sin(2.0 * np.pi * f * lt) for f in freqs) / len(freqs)
        pad[s_i:e_i] = sig * env * 0.35

    # Soft kick on beats 1 and 3
    kick = np.zeros(n, dtype=np.float64)
    for b in range(0, 16, 2):
        s_i = int(b * beat_sec * SAMPLE_RATE)
        e_i = min(n, s_i + int(0.22 * SAMPLE_RATE))
        lt = np.linspace(0.0, (e_i - s_i) / SAMPLE_RATE, e_i - s_i, endpoint=False)
        f_sw = 48.0 + 85.0 * np.exp(-lt / 0.025)
        kick[s_i:e_i] += np.sin(2.0 * np.pi * np.cumsum(f_sw) / SAMPLE_RATE) * np.exp(-lt / 0.09) * 0.52

    return pad + kick, pad * 0.95 + kick


def list_available_bgm_tracks() -> list[dict[str, str]]:
    """Return built-in copyright-free BGM tracks plus any user-uploaded custom MP3/WAV tracks."""
    items = [
        {"id": k, "label": v["label"], "description": v["description"], "source": "builtin"}
        for k, v in BUILTIN_BGM_TRACKS.items()
    ]
    if BGM_DIR.exists():
        for f in sorted(BGM_DIR.iterdir()):
            if f.is_file() and f.name.startswith("custom_") and f.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}:
                display = f.name[len("custom_") :]
                items.append(
                    {
                        "id": f"custom:{f.name}",
                        "label": f"Custom Track: {display}",
                        "description": "User uploaded background music track",
                        "source": "custom",
                    }
                )
    return items


def resolve_bgm_path(track_id: str) -> Path | None:
    """Resolve track_id into an existing audio file path (synthesizing built-in WAV loops on demand)."""
    if not track_id or track_id == "none":
        return None
    if track_id.startswith("custom:"):
        fname = Path(track_id.split(":", 1)[1]).name
        p = BGM_DIR / fname
        return p if p.exists() else None

    clean = track_id if track_id in BUILTIN_BGM_TRACKS else "phonk_pulse"
    out_path = BGM_DIR / f"builtin_{clean}_v1.wav"
    if out_path.exists() and out_path.stat().st_size > 10_000:
        return out_path

    if clean == "cyber_tension":
        l, r = _synth_cyber_tension()
    elif clean == "chill_hype":
        l, r = _synth_chill_hype()
    else:
        l, r = _synth_phonk_pulse()
    return _write_stereo_wav(out_path, l, r)
