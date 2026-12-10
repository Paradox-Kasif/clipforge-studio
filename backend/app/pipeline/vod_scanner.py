"""VOD & multi-hour local recording scanner (yt-dlp + fast audio peaks + optional Gemini verification)."""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from ..config import RAW_CLIPS_DIR, TEMP_DIR
from ..db import Database
from ..models import ScanCandidate, ScanJobRecord, VodScanRequest
from ..ws_manager import EventHub
from ..triggers.coordinator import TriggerCoordinator
from ..triggers.youtube_chat import extract_youtube_video_id
from .hype_audio import detect_audio_hype_peaks
from .renderer import extract_analysis_proxy

logger = logging.getLogger(__name__)


def slice_media_segment(
    source_path: str | Path,
    output_path: str | Path,
    *,
    start_sec: float,
    end_sec: float,
) -> Path:
    """Fast lossless/re-encoded segment extraction from a multi-hour recording."""
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    duration = max(1.0, end_sec - start_sec)
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start_sec):.2f}",
        "-i",
        str(source_path),
        "-t",
        f"{duration:.2f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    creationflags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    subprocess.run(cmd, check=True, capture_output=True, creationflags=creationflags)
    return output_path


def download_youtube_vod(url: str, dest_dir: Path, on_progress: Callable[[int], None] | None = None) -> Path:
    """Download a YouTube VOD using yt-dlp (prefers 1080p MP4)."""
    return download_stream_vod(url, dest_dir, source_type="youtube_url", on_progress=on_progress)


def download_stream_vod(
    url: str,
    dest_dir: Path,
    *,
    source_type: str = "youtube_url",
    on_progress: Callable[[int], None] | None = None,
) -> Path:
    """Download a YouTube or Kick VOD using yt-dlp (prefers 1080p MP4)."""
    import re
    import yt_dlp  # type: ignore

    dest_dir.mkdir(parents=True, exist_ok=True)
    cleaned_url = url.strip()
    if source_type == "youtube_url":
        vod_tag = extract_youtube_video_id(cleaned_url)
    else:
        if "kick.com" not in cleaned_url.lower():
            raise ValueError("Paste a valid Kick VOD URL (e.g. https://kick.com/channel/videos/...).")
        vod_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", cleaned_url.split("?")[0].rstrip("/").split("/")[-1])[:36] or str(int(time.time()))
    out_template = str(dest_dir / f"vod_{vod_tag}.%(ext)s")

    def _hook(d: dict) -> None:
        if d.get("status") == "downloading" and on_progress:
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            if total > 0:
                pct = int(min(45, max(5, (downloaded / total) * 45)))
                on_progress(pct)

    ydl_opts = {
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": out_template,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [_hook],
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(cleaned_url, download=True)
        filename = ydl.prepare_filename(info)
        mp4_path = Path(filename).with_suffix(".mp4")
        if mp4_path.exists():
            return mp4_path
        return Path(filename)


class VodScannerService:
    """Runs background 2-stage VOD/recording hype discovery jobs."""

    def __init__(
        self,
        *,
        db: Database,
        hub: EventHub,
        coordinator: TriggerCoordinator,
        gemini_analyze_fn: Callable[[Path, str, str], dict] | None = None,
    ) -> None:
        self.db = db
        self.hub = hub
        self.coordinator = coordinator
        self._gemini_analyze_fn = gemini_analyze_fn

    def start_scan(self, req: VodScanRequest) -> ScanJobRecord:
        job = self.db.create_scan_job(req.source_type, req.source_path_or_url)
        threading.Thread(
            target=self._run_scan_job,
            args=(job.id, req),
            daemon=True,
            name=f"vod-scan-{job.id}",
        ).start()
        return job

    def _broadcast_job(self, job: ScanJobRecord | None) -> None:
        if job:
            self.hub.publish_sync("scan_updated", job.model_dump())

    def _run_scan_job(self, job_id: int, req: VodScanRequest) -> None:
        try:
            source_path: Path
            if req.source_type in {"youtube_url", "kick_url"}:
                job = self.db.update_scan_job(job_id, status="downloading", progress=5)
                self._broadcast_job(job)
                source_path = download_stream_vod(
                    req.source_path_or_url,
                    TEMP_DIR / "vods",
                    source_type=req.source_type,
                    on_progress=lambda p: self._broadcast_job(
                        self.db.update_scan_job(job_id, progress=p)
                    ),
                )
            else:
                source_path = Path(req.source_path_or_url)
                if not source_path.exists():
                    raise FileNotFoundError(f"Local recording not found: {source_path}")

            job = self.db.update_scan_job(job_id, status="scanning_audio", progress=50)
            self._broadcast_job(job)

            peaks = detect_audio_hype_peaks(
                source_path,
                max_peaks=req.max_candidates,
                window_sec=float(req.clip_window_sec),
                min_separation_sec=max(30.0, float(req.clip_window_sec) * 0.8),
            )

            candidates: list[ScanCandidate] = []
            for idx, peak in enumerate(peaks):
                candidates.append(
                    ScanCandidate(
                        index=idx,
                        peak_sec=peak.peak_sec,
                        start_sec=peak.start_sec,
                        end_sec=peak.end_sec,
                        audio_score=peak.score,
                        hype_score=int(round(peak.score)),
                        event_type="audio_peak",
                        title=f"Hype Peak #{idx + 1} @ {int(peak.peak_sec // 60):02d}:{int(peak.peak_sec % 60):02d}",
                        summary=f"Audio spike {peak.rms_db} dB (z={peak.z_score})",
                    )
                )

            settings = self.db.get_effective_settings()
            if (
                req.verify_with_gemini
                and settings.gemini_enabled
                and settings.gemini_api_key
                and self._gemini_analyze_fn is not None
                and candidates
            ):
                job = self.db.update_scan_job(
                    job_id, status="analyzing_ai", progress=70, candidates=candidates
                )
                self._broadcast_job(job)

                for i, cand in enumerate(candidates):
                    proxy_path = TEMP_DIR / f"scan_{job_id}_cand_{i}.mp4"
                    try:
                        extract_analysis_proxy(
                            source_path,
                            proxy_path,
                            start_sec=cand.start_sec,
                            duration_sec=cand.end_sec - cand.start_sec,
                        )
                        result = self._gemini_analyze_fn(
                            proxy_path,
                            settings.gemini_api_key,
                            settings.gemini_model,
                        )
                        cand.hype_score = int(result.get("hype_score", cand.hype_score))
                        cand.event_type = str(result.get("event_type", cand.event_type))
                        cand.title = str(result.get("shorts_title") or cand.title)
                        cand.summary = str(result.get("summary") or cand.summary)
                        rel_start = float(result.get("recommended_start_sec", 0.0))
                        rel_end = float(result.get("recommended_end_sec", 0.0))
                        if rel_end > rel_start + 3.0:
                            base_s = cand.start_sec
                            cand.start_sec = round(base_s + rel_start, 2)
                            cand.end_sec = round(min(cand.end_sec, base_s + rel_end), 2)
                    except Exception as ai_exc:
                        logger.warning("Gemini candidate %d verification skipped: %s", i, ai_exc)
                    finally:
                        proxy_path.unlink(missing_ok=True)
                    pct = 70 + int(((i + 1) / len(candidates)) * 25)
                    self._broadcast_job(
                        self.db.update_scan_job(job_id, progress=pct, candidates=candidates)
                    )

            candidates.sort(key=lambda c: c.hype_score, reverse=True)
            job = self.db.update_scan_job(
                job_id,
                status="completed",
                progress=100,
                candidates=candidates,
                source_path_or_url=str(source_path),
            )
            self._broadcast_job(job)
        except Exception as exc:
            logger.exception("VOD scan job %d failed", job_id)
            job = self.db.update_scan_job(
                job_id, status="failed", error_message=str(exc)
            )
            self._broadcast_job(job)

    def extract_candidate_to_clip(
        self,
        job_id: int,
        candidate_index: int,
        layout_preset_id: int | None = None,
    ):
        """Slice a discovered VOD candidate into data/raw and enqueue it for 9:16 rendering."""
        job = self.db.get_scan_job(job_id)
        if not job:
            raise ValueError(f"Scan job {job_id} not found")
        target = next((c for c in job.candidates if c.index == candidate_index), None)
        if not target:
            raise ValueError(f"Candidate {candidate_index} not found in scan job {job_id}")

        source_path = Path(job.source_path_or_url)
        if not source_path.exists():
            raise FileNotFoundError(f"Source recording no longer available: {source_path}")

        out_raw = RAW_CLIPS_DIR / f"vod_scan_{job_id}_c{candidate_index}_{int(time.time())}.mp4"
        slice_media_segment(
            source_path,
            out_raw,
            start_sec=target.start_sec,
            end_sec=target.end_sec,
        )
        clip = self.coordinator.ingest_raw_file(
            raw_path=out_raw,
            trigger_source="vod_scan",
            triggered_by=f"VOD Scanner (Job #{job_id})",
            note=target.summary,
            layout_preset_id=layout_preset_id,
            hype_score=target.hype_score,
            event_type=target.event_type,
            title=target.title,
        )
        target.extracted_clip_id = clip.id
        self.db.update_scan_job(job_id, candidates=job.candidates)
        return clip
