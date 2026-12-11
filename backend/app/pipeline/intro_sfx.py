"""Studio-synthesized & custom-upload intro and outro music / SFX manager (48kHz stereo WAV)."""

from __future__ import annotations

import re
import shutil
import wave
from pathlib import Path
from typing import BinaryIO

import numpy as np
from scipy.signal import butter, sosfilt

from ..config import DATA_DIR

ASSETS_DIR = DATA_DIR / "assets"
INTRO_AUDIO_DIR = ASSETS_DIR / "intro"
OUTRO_AUDIO_DIR = ASSETS_DIR / "outro"
SAMPLE_RATE = 48000
ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg"}

INTRO_SFX_PRESETS: dict[str, str] = {
    "esports_whoosh_pop": "Whoosh + Sub-Bass Pop + Sparkle (0.42s — Recommended)",
    "sub_impact": "Heavy Esports Bass Drop + Crisp Air Snap (0.40s)",
    "arcade_spark": "Snappy Rising Synth Spark + Click (0.30s)",
    "hype_riser": "Hype Trap Intro Beat Drop (2.4s Music Sting)",
    "cyber_fanfare": "Esports Synth Intro Theme (2.8s Music Opening)",
    "none": "None (No Intro Audio)",
}

OUTRO_AUDIO_PRESETS: dict[str, str] = {
    "none": "None (No Outro Music)",
    "valorant_outro_drop": "Esports Bass Outro + Clean Fade (3.0s)",
    "chill_fade_out": "Lo-Fi Warm Chord Outro (3.5s)",
    "hype_sting_out": "Snappy Victory Synth Sting (2.2s)",
    "cinematic_boom": "Deep Sub-Boom Tail Fade (2.6s)",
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

    tb = np.maximum(0.0, t - 0.065)
    active_b = (t >= 0.065).astype(np.float64)
    inst_freq = 44.0 + 150.0 * np.exp(-tb / 0.045)
    phase = 2.0 * np.pi * np.cumsum(inst_freq) / SAMPLE_RATE
    bass_env = active_b * np.minimum(1.0, tb / 0.004) * np.exp(-tb / 0.085)
    bass = np.tanh(np.sin(phase) * 1.65) * bass_env * 0.85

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

    left = whoosh_l + bass + chime1 * 0.42 + chime2 * 0.30
    right = whoosh_r + bass + chime1 * 0.30 + chime2 * 0.42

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


def _synth_hype_riser() -> tuple[np.ndarray, np.ndarray]:
    """2.40s punchy esports trap intro music sting (riser into heavy 808 + synth stab)."""
    dur = 2.40
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(19)

    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)

    # 0.0-0.65s upward noise sweep + pitch riser
    sos_rise = butter(4, [900, 6800], btype="bandpass", fs=SAMPLE_RATE, output="sos")
    rise_env = np.where(t < 0.65, (t / 0.65) ** 2.4, np.exp(-(t - 0.65) / 0.09))
    left += sosfilt(sos_rise, rng.standard_normal(n)) * rise_env * 0.28
    right += sosfilt(sos_rise, rng.standard_normal(n)) * rise_env * 0.28

    # Kick hits at 0.65s, 1.10s, 1.55s
    for k_start, base_f in ((0.65, 44.0), (1.10, 44.0), (1.55, 52.0)):
        s_i = int(k_start * SAMPLE_RATE)
        e_i = min(n, s_i + int(0.45 * SAMPLE_RATE))
        lt = np.linspace(0.0, (e_i - s_i) / SAMPLE_RATE, e_i - s_i, endpoint=False)
        sw = base_f + 135.0 * np.exp(-lt / 0.026)
        k = np.tanh(np.sin(2.0 * np.pi * np.cumsum(sw) / SAMPLE_RATE) * 1.6) * np.exp(-lt / 0.16) * 0.80
        left[s_i:e_i] += k
        right[s_i:e_i] += k

    # Melodic dark minor synth stabs after drop
    notes = [(0.65, 293.66), (0.95, 349.23), (1.25, 440.0), (1.55, 392.0), (1.85, 329.63)]
    for st, freq in notes:
        s_i = int(st * SAMPLE_RATE)
        e_i = min(n, s_i + int(0.35 * SAMPLE_RATE))
        lt = np.linspace(0.0, (e_i - s_i) / SAMPLE_RATE, e_i - s_i, endpoint=False)
        env = np.minimum(1.0, lt / 0.008) * np.exp(-lt / 0.14)
        tone = (0.65 * np.sin(2.0 * np.pi * freq * lt) + 0.35 * np.sin(2.0 * np.pi * freq * 2.0 * lt)) * env * 0.38
        left[s_i:e_i] += tone * 1.05
        right[s_i:e_i] += tone * 0.92

    fade_n = int(SAMPLE_RATE * 0.35)
    fade = np.linspace(1.0, 0.0, fade_n)
    left[-fade_n:] *= fade
    right[-fade_n:] *= fade
    return left, right


def _synth_cyber_fanfare() -> tuple[np.ndarray, np.ndarray]:
    """2.80s futuristic Valorant-inspired synth intro opening."""
    dur = 2.80
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)

    # Warm sub pad (A1 -> C2 -> E2)
    f_pad = np.where(t < 1.2, 55.0, np.where(t < 2.0, 65.41, 82.41))
    pad_ph = 2.0 * np.pi * np.cumsum(f_pad) / SAMPLE_RATE
    pad = np.tanh(np.sin(pad_ph) * 1.3) * np.minimum(1.0, t / 0.12) * 0.50

    # Arpeggio motif
    arp_seq = [220.0, 261.63, 329.63, 440.0, 392.0, 329.63, 440.0, 523.25]
    step = 0.28
    left = pad.copy()
    right = pad.copy()
    for idx, freq in enumerate(arp_seq):
        st = 0.15 + idx * step
        s_i = int(st * SAMPLE_RATE)
        if s_i >= n:
            break
        e_i = min(n, s_i + int(0.42 * SAMPLE_RATE))
        lt = np.linspace(0.0, (e_i - s_i) / SAMPLE_RATE, e_i - s_i, endpoint=False)
        env = np.minimum(1.0, lt / 0.008) * np.exp(-lt / 0.18)
        sig = (0.7 * np.sin(2.0 * np.pi * freq * lt) + 0.3 * np.sin(2.0 * np.pi * freq * 1.5 * lt)) * env * 0.42
        pan = 0.35 if idx % 2 == 0 else 0.65
        left[s_i:e_i] += sig * (1.0 - pan * 0.4)
        right[s_i:e_i] += sig * (0.6 + pan * 0.4)

    fade_n = int(SAMPLE_RATE * 0.45)
    fade = np.linspace(1.0, 0.0, fade_n)
    left[-fade_n:] *= fade
    right[-fade_n:] *= fade
    return left, right


# ── Outro Built-in Synthesizers ──────────────────────────────────────────────


def _synth_valorant_outro_drop() -> tuple[np.ndarray, np.ndarray]:
    """3.0s crisp esports bass outro with warm descending synth tail."""
    dur = 3.00
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(77)

    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)

    # Descending chord hits
    chords = [
        (0.05, (220.0, 261.63, 329.63)),  # Am
        (0.85, (196.0, 246.94, 293.66)),  # G
        (1.65, (174.61, 220.0, 261.63)),  # F
    ]
    for st, freqs in chords:
        s_i = int(st * SAMPLE_RATE)
        e_i = min(n, s_i + int(1.15 * SAMPLE_RATE))
        lt = np.linspace(0.0, (e_i - s_i) / SAMPLE_RATE, e_i - s_i, endpoint=False)
        env = np.minimum(1.0, lt / 0.04) * np.exp(-lt / 0.55)
        chord = sum(np.sin(2.0 * np.pi * f * lt) for f in freqs) / len(freqs)
        left[s_i:e_i] += chord * env * 0.48
        right[s_i:e_i] += chord * env * 0.45

        # Soft 808 hit on each chord change
        k_e = min(n, s_i + int(0.45 * SAMPLE_RATE))
        kt = np.linspace(0.0, (k_e - s_i) / SAMPLE_RATE, k_e - s_i, endpoint=False)
        sw = 42.0 + 95.0 * np.exp(-kt / 0.03)
        k = np.tanh(np.sin(2.0 * np.pi * np.cumsum(sw) / SAMPLE_RATE) * 1.45) * np.exp(-kt / 0.20) * 0.65
        left[s_i:k_e] += k
        right[s_i:k_e] += k

    # Soft shimmer tail
    sos_sh = butter(4, [2500, 7500], btype="bandpass", fs=SAMPLE_RATE, output="sos")
    sh = sosfilt(sos_sh, rng.standard_normal(n)) * np.exp(-t / 1.1) * 0.12
    left += sh
    right += sh * 0.9

    fade_n = int(SAMPLE_RATE * 0.65)
    fade = np.linspace(1.0, 0.0, fade_n)
    left[-fade_n:] *= fade
    right[-fade_n:] *= fade
    return left, right


def _synth_chill_fade_out() -> tuple[np.ndarray, np.ndarray]:
    """3.5s smooth lo-fi warm Rhodes chord outro."""
    dur = 3.50
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)

    chords = [
        (0.0, 1.75, (196.00, 246.94, 293.66, 369.99)),  # Gmaj7
        (1.75, 3.50, (130.81, 164.81, 196.00, 246.94)),  # Cmaj7
    ]
    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)
    for st, en, freqs in chords:
        s_i = int(st * SAMPLE_RATE)
        e_i = min(n, int(en * SAMPLE_RATE))
        lt = np.linspace(0.0, (e_i - s_i) / SAMPLE_RATE, e_i - s_i, endpoint=False)
        env = np.minimum(1.0, lt / 0.12) * np.exp(-lt / 1.35)
        sig = sum(np.sin(2.0 * np.pi * f * lt) for f in freqs) / len(freqs)
        trem = 0.88 + 0.12 * np.sin(2.0 * np.pi * 3.5 * lt)
        left[s_i:e_i] += sig * env * trem * 0.58
        right[s_i:e_i] += sig * env * (1.0 - 0.12 * np.sin(2.0 * np.pi * 3.5 * lt)) * 0.56

    fade_in = int(SAMPLE_RATE * 0.25)
    left[:fade_in] *= np.linspace(0.0, 1.0, fade_in)
    right[:fade_in] *= np.linspace(0.0, 1.0, fade_in)
    fade_out = int(SAMPLE_RATE * 0.75)
    left[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)
    right[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)
    return left, right


def _synth_hype_sting_out() -> tuple[np.ndarray, np.ndarray]:
    """2.2s snappy victory synth chord + crisp down-whoosh sting."""
    dur = 2.20
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)

    # Resolving upward fifth victory chord (D4 + A4 + D5)
    freqs = (293.66, 440.0, 587.33)
    env = np.minimum(1.0, t / 0.025) * np.exp(-t / 0.75)
    chord = sum(np.sin(2.0 * np.pi * f * t) for f in freqs) / len(freqs)
    sub = np.sin(2.0 * np.pi * np.cumsum(48.0 + 80.0 * np.exp(-t / 0.04)) / SAMPLE_RATE) * np.exp(-t / 0.35) * 0.65

    left = chord * env * 0.55 + sub
    right = chord * env * 0.52 + sub
    fade_n = int(SAMPLE_RATE * 0.45)
    left[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    right[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    return left, right


def _synth_cinematic_boom() -> tuple[np.ndarray, np.ndarray]:
    """2.6s deep cinematic sub-boom tail fade for dramatic clutches."""
    dur = 2.60
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(91)

    freq = 34.0 + 115.0 * np.exp(-t / 0.06)
    phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    boom = np.tanh(np.sin(phase) * 1.7) * np.minimum(1.0, t / 0.015) * np.exp(-t / 0.85) * 0.88

    sos_low = butter(3, [140, 950], btype="bandpass", fs=SAMPLE_RATE, output="sos")
    rumble_l = sosfilt(sos_low, rng.standard_normal(n)) * np.exp(-t / 0.65) * 0.25
    rumble_r = sosfilt(sos_low, rng.standard_normal(n)) * np.exp(-t / 0.65) * 0.25

    left = boom + rumble_l
    right = boom + rumble_r
    fade_n = int(SAMPLE_RATE * 0.55)
    left[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    right[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    return left, right


# ── Public Track Management (Intro & Outro) ──────────────────────────────────


def _list_custom_tracks(directory: Path, kind_label: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if directory.exists():
        for f in sorted(directory.iterdir()):
            if f.is_file() and f.name.startswith("custom_") and f.suffix.lower() in ALLOWED_AUDIO_EXTS:
                display = f.name[len("custom_") :]
                items.append(
                    {
                        "id": f"custom:{f.name}",
                        "filename": f.name,
                        "label": f"Custom {kind_label}: {display}",
                        "description": f"User uploaded {kind_label.lower()} audio",
                        "source": "custom",
                    }
                )
    return items


def _save_custom_audio(directory: Path, orig_filename: str, file_obj: BinaryIO) -> str:
    clean_name = Path(orig_filename or "audio.mp3").name
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise ValueError("Unsupported audio format. Upload an .mp3, .wav, .m4a, or .ogg file.")
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(clean_name).stem).strip("._") or "track"
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / f"custom_{safe_stem}{ext}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file_obj, out)
    return f"custom:{dest.name}"


def _delete_custom_audio(directory: Path, filename: str) -> bool:
    safe_name = Path(filename).name
    if not safe_name or safe_name != filename or not safe_name.startswith("custom_"):
        return False
    target = (directory / safe_name).resolve()
    if not directory.exists() or target.parent != directory.resolve():
        return False
    if target.is_file():
        target.unlink(missing_ok=True)
        return True
    return False


def list_intro_audio_tracks() -> list[dict[str, str]]:
    """Return built-in intro audio/music options plus user-uploaded custom intro files."""
    items = [
        {
            "id": k,
            "filename": "",
            "label": v,
            "description": v,
            "source": "builtin",
        }
        for k, v in INTRO_SFX_PRESETS.items()
    ]
    items.extend(_list_custom_tracks(INTRO_AUDIO_DIR, "Intro"))
    return items


def list_outro_audio_tracks() -> list[dict[str, str]]:
    """Return built-in outro music options plus user-uploaded custom outro files."""
    items = [
        {
            "id": k,
            "filename": "",
            "label": v,
            "description": v,
            "source": "builtin",
        }
        for k, v in OUTRO_AUDIO_PRESETS.items()
    ]
    items.extend(_list_custom_tracks(OUTRO_AUDIO_DIR, "Outro"))
    return items


def save_custom_intro_audio(orig_filename: str, file_obj: BinaryIO) -> str:
    return _save_custom_audio(INTRO_AUDIO_DIR, orig_filename, file_obj)


def delete_custom_intro_audio(filename: str) -> bool:
    return _delete_custom_audio(INTRO_AUDIO_DIR, filename)


def save_custom_outro_audio(orig_filename: str, file_obj: BinaryIO) -> str:
    return _save_custom_audio(OUTRO_AUDIO_DIR, orig_filename, file_obj)


def delete_custom_outro_audio(filename: str) -> bool:
    return _delete_custom_audio(OUTRO_AUDIO_DIR, filename)


def resolve_intro_audio_path(track_id: str = "esports_whoosh_pop") -> Path | None:
    """Resolve built-in intro preset or custom:<filename> into an existing audio file path."""
    if not track_id or track_id == "none":
        return None
    if track_id.startswith("custom:"):
        fname = Path(track_id.split(":", 1)[1]).name
        p = INTRO_AUDIO_DIR / fname
        return p if p.is_file() else None

    clean = track_id if track_id in INTRO_SFX_PRESETS and track_id != "none" else "esports_whoosh_pop"
    out_path = ASSETS_DIR / f"intro_sfx_{clean}_v1.wav"
    if out_path.exists() and out_path.stat().st_size > 1000:
        return out_path

    if clean == "sub_impact":
        l, r = _synth_sub_impact()
    elif clean == "arcade_spark":
        l, r = _synth_arcade_spark()
    elif clean == "hype_riser":
        l, r = _synth_hype_riser()
    elif clean == "cyber_fanfare":
        l, r = _synth_cyber_fanfare()
    else:
        l, r = _synth_esports_whoosh_pop()
    return _write_stereo_wav(out_path, l, r)


def ensure_intro_sfx_wav(preset: str = "esports_whoosh_pop") -> Path | None:
    """Backwards-compatible alias for resolving built-in or custom intro audio."""
    return resolve_intro_audio_path(preset)


def resolve_outro_audio_path(track_id: str = "none") -> Path | None:
    """Resolve built-in outro preset or custom:<filename> into an existing audio file path."""
    if not track_id or track_id == "none":
        return None
    if track_id.startswith("custom:"):
        fname = Path(track_id.split(":", 1)[1]).name
        p = OUTRO_AUDIO_DIR / fname
        return p if p.is_file() else None

    if track_id not in OUTRO_AUDIO_PRESETS or track_id == "none":
        return None

    out_path = OUTRO_AUDIO_DIR / f"builtin_{track_id}_v1.wav"
    if out_path.exists() and out_path.stat().st_size > 1000:
        return out_path

    if track_id == "chill_fade_out":
        l, r = _synth_chill_fade_out()
    elif track_id == "hype_sting_out":
        l, r = _synth_hype_sting_out()
    elif track_id == "cinematic_boom":
        l, r = _synth_cinematic_boom()
    else:
        l, r = _synth_valorant_outro_drop()
    return _write_stereo_wav(out_path, l, r)
