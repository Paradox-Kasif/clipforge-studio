"""Fast local audio energy / loudness spike detector for long stream recordings."""

from __future__ import annotations

import array
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AudioPeak:
    peak_sec: float
    start_sec: float
    end_sec: float
    rms_db: float
    z_score: float
    score: float  # normalized 0-100


def detect_audio_hype_peaks(
    media_path: str | Path,
    *,
    max_peaks: int = 8,
    window_sec: float = 45.0,
    min_separation_sec: float = 40.0,
    bucket_sec: float = 0.5,
    pre_roll_ratio: float = 0.65,
) -> list[AudioPeak]:
    """
    Decode audio to lightweight 8kHz mono s16le PCM via FFmpeg and locate
    loudness/excitement spikes (screams, clutches, hype reactions).
    Works fast even on multi-hour 1080p60 recordings because video is skipped (-vn).
    """
    media_path = Path(media_path)
    if not media_path.exists():
        raise FileNotFoundError(f"Media file not found: {media_path}")

    sample_rate = 8000
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "s16le",
        "pipe:1",
    ]

    creationflags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
    )

    samples_per_bucket = int(sample_rate * bucket_sec)
    bytes_per_bucket = samples_per_bucket * 2  # 16-bit PCM

    bucket_rms: list[float] = []
    assert proc.stdout is not None
    try:
        while True:
            chunk = proc.stdout.read(bytes_per_bucket)
            if not chunk:
                break
            usable_len = (len(chunk) // 2) * 2
            if usable_len == 0:
                continue
            samples = array.array("h")
            samples.frombytes(chunk[:usable_len])
            sq_sum = 0.0
            for s in samples:
                sq_sum += s * s
            rms = math.sqrt(sq_sum / len(samples)) / 32768.0
            bucket_rms.append(rms)
    finally:
        proc.stdout.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        if proc.stderr:
            proc.stderr.close()
        ret = proc.wait()

    if ret != 0 and not bucket_rms:
        err = stderr_bytes.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"FFmpeg audio scan failed: {err}")

    if not bucket_rms:
        return []

    total_duration = len(bucket_rms) * bucket_sec

    # Smooth with a 3-bucket (1.5s) moving average so isolated single clicks don't dominate
    smoothed: list[float] = []
    n = len(bucket_rms)
    for i in range(n):
        lo = max(0, i - 1)
        hi = min(n, i + 2)
        smoothed.append(sum(bucket_rms[lo:hi]) / (hi - lo))

    mean_rms = sum(smoothed) / n
    variance = sum((x - mean_rms) ** 2 for x in smoothed) / max(n, 1)
    std_rms = math.sqrt(variance) or 1e-6

    # Rank buckets by smoothed RMS descending with non-maximum suppression
    indexed = sorted(enumerate(smoothed), key=lambda pair: pair[1], reverse=True)
    selected_indices: list[int] = []
    min_sep_buckets = max(1, int(min_separation_sec / bucket_sec))

    for idx, val in indexed:
        if val <= 1e-5:
            break
        if all(abs(idx - prev) >= min_sep_buckets for prev in selected_indices):
            selected_indices.append(idx)
            if len(selected_indices) >= max_peaks:
                break

    max_val = max(smoothed) or 1e-6
    peaks: list[AudioPeak] = []
    for idx in selected_indices:
        peak_sec = round(idx * bucket_sec + bucket_sec / 2.0, 2)
        rms = smoothed[idx]
        rms_db = round(20.0 * math.log10(max(rms, 1e-7)), 2)
        z_score = round((rms - mean_rms) / std_rms, 2)

        # Combine relative loudness and z-score into an intuitive 0-100 score
        rel_component = min(1.0, rms / max_val) * 55.0
        z_component = min(1.0, max(0.0, z_score / 3.5)) * 45.0
        score = round(min(100.0, max(10.0, rel_component + z_component)), 1)

        pre_roll = window_sec * pre_roll_ratio
        post_roll = window_sec * (1.0 - pre_roll_ratio)
        start_sec = round(max(0.0, peak_sec - pre_roll), 2)
        end_sec = round(min(total_duration, peak_sec + post_roll), 2)
        if end_sec - start_sec < min(window_sec, total_duration):
            if start_sec == 0.0:
                end_sec = round(min(total_duration, window_sec), 2)
            elif end_sec >= total_duration:
                start_sec = round(max(0.0, total_duration - window_sec), 2)

        peaks.append(
            AudioPeak(
                peak_sec=peak_sec,
                start_sec=start_sec,
                end_sec=end_sec,
                rms_db=rms_db,
                z_score=z_score,
                score=score,
            )
        )

    peaks.sort(key=lambda p: p.score, reverse=True)
    return peaks
