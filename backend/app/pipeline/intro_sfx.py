"""Studio-synthesized catchy split-second intro hook SFX (48kHz stereo WAV, copyright-free)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

from ..config import DATA_DIR

ASSETS_DIR = DATA_DIR / "assets"
SAMPLE_RATE = 48000

INTRO_SFX_PRESETS: dict[str, str] = {
    "esports_whoosh_pop": "Whoosh + Sub-Bass Pop + Crystalline Sparkle (0.42s — Recommended)",
    "sub_impact": "Heavy Esports Bass Drop + Crisp Air Snap (0.40s)",
    "arcade_spark": "Snappy Rising Synth Spark + Click (0.30s)",
    "none": "None (No intro SFX)",
}


def _write_stereo_wav(path: Path, left: np.ndarray, right: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    scale = 0.90 / peak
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


def _synth_esports_whoosh_pop() -> tuple[np.ndarray, np.ndarray]:
    """
    0.42s high-retention esports opening hook:
      - 0.00-0.13s: Fast stereo air whoosh swell
      - 0.07-0.30s: Tight 808 sub-bass pitch-drop thump (185Hz -> 44Hz)
      - 0.07-0.28s: Bright Valorant-style harmonic double-spark chime (880/1320/1760Hz)
    """
    dur = 0.42
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(42)

    # 1. Stereo air whoosh riser peaking right at t=0.085s
    noise_l = rng.standard_normal(n)
    noise_r = rng.standard_normal(n)
    sos_air = butter(4, [650, 6200], btype="bandpass", fs=SAMPLE_RATE, output="sos")
    whoosh_l = sosfilt(sos_air, noise_l)
    whoosh_r = sosfilt(sos_air, noise_r)
    whoosh_env = np.where(
        t < 0.085,
        (t / 0.085) ** 2.2,
        np.exp(-((t - 0.085) / 0.055)),
    )
    whoosh_l *= whoosh_env * 0.42
    whoosh_r *= whoosh_env * 0.42

    # 2. Punchy Sub-Bass Drop starting at t=0.065s
    tb = np.maximum(0.0, t - 0.065)
    active_b = (t >= 0.065).astype(np.float64)
    inst_freq = 44.0 + 150.0 * np.exp(-tb / 0.045)
    phase = 2.0 * np.pi * np.cumsum(inst_freq) / SAMPLE_RATE
    bass_env = active_b * np.minimum(1.0, tb / 0.004) * np.exp(-tb / 0.085)
    bass = np.tanh(np.sin(phase) * 1.65) * bass_env * 0.85

    # 3. Crisp Crystalline Attention Pop / Double-Chime (phone-speaker friendly!)
    tc1 = np.maximum(0.0, t - 0.068)
    act1 = (t >= 0.068).astype(np.float64)
    chime1 = (
        0.55 * np.sin(2.0 * np.pi * 880.0 * tc1)
        + 0.35 * np.sin(2.0 * np.pi * 1318.5 * tc1)
        + 0.20 * np.sin(2.0 * np.pi * 1760.0 * tc1)
    ) * act1 * np.minimum(1.0, tc1 / 0.002) * np.exp(-tc1 / 0.070)

    tc2 = np.maximum(0.0, t - 0.135)
    act2 = (t >= 0.135).astype(np.float64)
    chime2 = (
        0.50 * np.sin(2.0 * np.pi * 1174.7 * tc2)
        + 0.35 * np.sin(2.0 * np.pi * 1760.0 * tc2)
        + 0.25 * np.sin(2.0 * np.pi * 2349.3 * tc2)
    ) * act2 * np.minimum(1.0, tc2 / 0.002) * np.exp(-tc2 / 0.085)

    # Slight stereo widening between chime 1 & chime 2
    left = whoosh_l + bass + chime1 * 0.42 + chime2 * 0.30
    right = whoosh_r + bass + chime1 * 0.30 + chime2 * 0.42

    # Smooth tail fade-out to guarantee zero clicks
    fade_n = int(SAMPLE_RATE * 0.025)
    fade = np.linspace(1.0, 0.0, fade_n)
    left[-fade_n:] *= fade
    right[-fade_n:] *= fade
    return left, right


def _synth_sub_impact() -> tuple[np.ndarray, np.ndarray]:
    """0.40s cinematic gaming bass impact + crisp metallic snap."""
    dur = 0.40
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(7)

    inst_freq = 38.0 + 190.0 * np.exp(-t / 0.032)
    phase = 2.0 * np.pi * np.cumsum(inst_freq) / SAMPLE_RATE
    bass = np.tanh(np.sin(phase) * 1.9) * np.minimum(1.0, t / 0.003) * np.exp(-t / 0.11) * 0.92

    sos_snap = butter(4, [1800, 9000], btype="bandpass", fs=SAMPLE_RATE, output="sos")
    snap_l = sosfilt(sos_snap, rng.standard_normal(n)) * np.exp(-t / 0.028) * 0.55
    snap_r = sosfilt(sos_snap, rng.standard_normal(n)) * np.exp(-t / 0.028) * 0.55

    left = bass + snap_l
    right = bass + snap_r
    fade_n = int(SAMPLE_RATE * 0.025)
    left[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    right[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    return left, right


def _synth_arcade_spark() -> tuple[np.ndarray, np.ndarray]:
    """0.30s snappy futuristic rising synth blip + punch."""
    dur = 0.30
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)

    freq = 440.0 * (2.0 ** (np.minimum(t, 0.14) / 0.085))
    phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    env = np.minimum(1.0, t / 0.005) * np.exp(-np.maximum(0.0, t - 0.10) / 0.065)
    synth = (0.7 * np.sin(phase) + 0.3 * np.sin(phase * 2.0)) * env * 0.72

    thump_f = 55.0 + 120.0 * np.exp(-t / 0.03)
    thump = np.sin(2.0 * np.pi * np.cumsum(thump_f) / SAMPLE_RATE) * np.exp(-t / 0.055) * 0.55

    left = synth + thump
    right = synth * 0.92 + thump
    fade_n = int(SAMPLE_RATE * 0.02)
    left[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    right[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    return left, right


def ensure_intro_sfx_wav(preset: str = "esports_whoosh_pop") -> Path | None:
    """Return path to cached studio WAV for the chosen intro SFX preset (or None if disabled)."""
    if not preset or preset == "none":
        return None
    clean = preset if preset in INTRO_SFX_PRESETS else "esports_whoosh_pop"
    out_path = ASSETS_DIR / f"intro_sfx_{clean}_v1.wav"
    if out_path.exists() and out_path.stat().st_size > 1000:
        return out_path

    if clean == "sub_impact":
        l, r = _synth_sub_impact()
    elif clean == "arcade_spark":
        l, r = _synth_arcade_spark()
    else:
        l, r = _synth_esports_whoosh_pop()
    return _write_stereo_wav(out_path, l, r)
