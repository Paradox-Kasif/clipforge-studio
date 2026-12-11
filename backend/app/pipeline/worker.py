"""Background clip processing worker (AI analysis -> captions -> RTX 3080 9:16 render -> auto-publish)."""

from __future__ import annotations

import logging
import queue
import shutil
import threading
import time
from pathlib import Path

from ..config import CAPTIONS_DIR, RENDERED_CLIPS_DIR, TEMP_DIR, THUMBS_DIR, resolve_project_path
from ..db import Database
from ..models import CaptionSegment, ClipRecord
from ..publishers.discord_webhook import send_discord_clip_drop
from ..publishers.instagram_reels import publish_instagram_reel
from ..publishers.media_stager import MediaStager
from ..publishers.youtube_shorts import upload_youtube_short
from ..ws_manager import EventHub
from .bgm_engine import resolve_bgm_path
from .captions import generate_ass_subtitles, transcribe_with_faster_whisper
from .meme_stickers import plan_meme_stickers
from .overlays import prepare_video_overlays
from .gemini_analyzer import analyze_valorant_clip, transcribe_clip_with_gemini
from .hype_audio import detect_audio_hype_peaks
from .intro_sfx import (
    ensure_intro_sfx_wav,
    resolve_intro_audio_path,
    resolve_outro_audio_path,
)
from .renderer import (
    extract_analysis_proxy,
    extract_thumbnail,
    probe_media,
    render_vertical_clip,
)
from .thumbnail_generator import extract_clip_reference_frames, generate_ai_thumbnail

logger = logging.getLogger(__name__)


class PipelineWorker:
    """Single-concurrency Game-Safe background worker with pause/resume support."""

    def __init__(
        self,
        *,
        db: Database,
        hub: EventHub,
        stager: MediaStager,
    ) -> None:
        self.db = db
        self.hub = hub
        self.stager = stager
        self._queue: queue.Queue[tuple[int, bool]] = queue.Queue()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_clip_id: int | None = None

    def start(self) -> None:
        settings = self.db.get_effective_settings()
        if settings.pause_renders_in_game:
            self._pause_event.set()
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="clipforge-pipeline-worker",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._queue.put((-1, False))
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def enqueue(self, clip_id: int, *, render_only: bool = False) -> None:
        self.db.update_clip(clip_id, status="queued", error_message=None)
        self._broadcast_clip(clip_id)
        self._queue.put((clip_id, render_only))

    def set_paused(self, paused: bool) -> dict[str, object]:
        if paused:
            self._pause_event.set()
        else:
            self._pause_event.clear()
        self.db.update_settings({"pause_renders_in_game": paused})
        status = self.get_status()
        self.hub.publish_sync("worker_status", status)
        return status

    def get_status(self) -> dict[str, object]:
        return {
            "paused": self._pause_event.is_set(),
            "active_clip_id": self._active_clip_id,
            "queued_count": self._queue.qsize(),
        }

    def _broadcast_clip(self, clip_id: int) -> ClipRecord | None:
        clip = self.db.get_clip(clip_id)
        if clip:
            self.hub.publish_sync("clip_updated", clip.model_dump())
        return clip

    def _run(self) -> None:
        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                time.sleep(0.5)
                continue
            try:
                clip_id, render_only = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if clip_id == -1:
                break
            while self._pause_event.is_set() and not self._stop_event.is_set():
                time.sleep(0.5)
            if self._stop_event.is_set():
                break

            self._active_clip_id = clip_id
            self.hub.publish_sync("worker_status", self.get_status())
            try:
                self._process_clip(clip_id, render_only=render_only)
            except Exception as exc:
                logger.exception("Pipeline failed for clip #%d", clip_id)
                self.db.update_clip(
                    clip_id,
                    status="failed",
                    error_message=str(exc),
                )
                self._broadcast_clip(clip_id)
            finally:
                self._active_clip_id = None
                self.hub.publish_sync("worker_status", self.get_status())
                self._queue.task_done()

    def _process_clip(self, clip_id: int, *, render_only: bool) -> None:
        clip = self.db.get_clip(clip_id)
        if not clip:
            return

        settings = self.db.get_effective_settings()
        raw_path = Path(clip.raw_path)
        if not raw_path.exists():
            raise FileNotFoundError(f"Raw clip file missing: {raw_path}")

        info = probe_media(raw_path)
        start_sec = clip.start_sec
        end_sec = clip.end_sec if clip.end_sec > start_sec else info.duration_sec

        # Stage 1: AI & Hype Analysis (skipped on manual re-render)
        if not render_only:
            self.db.update_clip(clip_id, status="analyzing", progress=15, duration_sec=info.duration_sec)
            self._broadcast_clip(clip_id)

            ai_success = False
            if (
                settings.gemini_enabled
                and settings.gemini_api_key
                and clip.trigger_source != "simulation"
            ):
                proxy_path = TEMP_DIR / f"proxy_clip_{clip_id}.mp4"
                try:
                    window_start = max(0.0, float(start_sec))
                    window_dur = max(1.0, float(end_sec) - window_start) if end_sec > window_start else info.duration_sec
                    extract_analysis_proxy(
                        raw_path,
                        proxy_path,
                        start_sec=window_start,
                        duration_sec=window_dur if window_start > 0.1 or window_dur < info.duration_sec - 0.5 else None,
                    )
                    analysis = analyze_valorant_clip(
                        proxy_path,
                        api_key=settings.gemini_api_key,
                        model=settings.gemini_model,
                        language_style=settings.content_language_style,
                    )
                    rec_s = float(analysis.get("recommended_start_sec", 0.0)) + window_start
                    rec_e = float(analysis.get("recommended_end_sec", window_dur)) + window_start
                    if window_start <= rec_s < rec_e <= info.duration_sec + 0.5 and (rec_e - rec_s) >= 3.0:
                        start_sec = round(rec_s, 2)
                        end_sec = round(min(info.duration_sec, rec_e), 2)

                    peak_sec = analysis.get("peak_moment_sec")
                    if peak_sec is not None:
                        peak_val = float(peak_sec) + window_start
                        if not (start_sec <= peak_val <= end_sec):
                            peak_val = round((start_sec + end_sec) / 2.0, 2)
                    else:
                        peak_val = round((start_sec + end_sec) / 2.0, 2)

                    self.db.update_clip(
                        clip_id,
                        hype_score=int(analysis.get("hype_score", 75)),
                        event_type=str(analysis.get("event_type", "highlight")),
                        valorant_tags=list(analysis.get("valorant_tags", [])),
                        title=str(analysis.get("shorts_title") or clip.title),
                        caption_hook=str(analysis.get("caption_hook", "")),
                        thumbnail_hook=str(
                            analysis.get("thumbnail_hook")
                            or analysis.get("caption_hook")
                            or "BHAI 1v4?!"
                        )[:48],
                        description=str(analysis.get("description", "")),
                        hashtags=list(analysis.get("hashtags", [])),
                        start_sec=start_sec,
                        end_sec=end_sec,
                        peak_moment_sec=round(peak_val, 2),
                        progress=35,
                    )
                    ai_success = True
                except Exception as exc:
                    logger.warning("Gemini analysis fallback for clip #%d: %s", clip_id, exc)
                finally:
                    proxy_path.unlink(missing_ok=True)

            if not ai_success:
                # Zero-API local fallback: analyze audio loudness spikes to compute hype score & smart trim
                hype_score = clip.hype_score or 72
                if info.has_audio:
                    try:
                        peaks = detect_audio_hype_peaks(
                            raw_path,
                            max_peaks=1,
                            window_sec=min(float(settings.default_clip_duration_sec), info.duration_sec),
                            min_separation_sec=5.0,
                        )
                        if peaks:
                            hype_score = max(hype_score, int(round(peaks[0].score)))
                            already_windowed = (end_sec - start_sec) <= float(settings.default_clip_duration_sec) + 2.0
                            if not already_windowed and info.duration_sec > settings.default_clip_duration_sec + 5:
                                start_sec = peaks[0].start_sec
                                end_sec = peaks[0].end_sec
                    except Exception as exc:
                        logger.debug("Local audio peak check skipped: %s", exc)

                is_hinglish = settings.content_language_style == "hinglish_gaming"
                default_tags = (
                    ["4K", "CLUTCH", "VALORANT", "DEMO"]
                    if clip.trigger_source == "simulation"
                    else [clip.trigger_source.upper(), "VALORANT"]
                )
                default_desc = (
                    f"{clip.note or ('Bhai kya crazy Valorant moment tha live stream pe!' if is_hinglish else 'Insane Valorant stream moment captured live!')}\n"
                    "Clipped automatically with ClipForge."
                )
                default_hashtags = (
                    ["valorantindia", "valorantclips", "valorant", "shorts", "reels", "gamingindia"]
                    if is_hinglish
                    else ["valorant", "valorantclips", "shorts", "reels", "gaming"]
                )
                self.db.update_clip(
                    clip_id,
                    hype_score=hype_score,
                    event_type="clutch" if clip.trigger_source == "simulation" else clip.event_type,
                    valorant_tags=clip.valorant_tags or default_tags,
                    title=clip.title or (f"BHAI 4K CLUTCH LIVE! #{clip_id}" if is_hinglish else f"Insane Valorant Moment #{clip_id}"),
                    caption_hook=clip.caption_hook or ("BHAI CLUTCH DEKHO!" if is_hinglish else "WAIT FOR THE CLUTCH"),
                    thumbnail_hook=clip.thumbnail_hook or ("BHAI 4K?!" if is_hinglish else "INSANE CLUTCH"),
                    description=clip.description or default_desc,
                    hashtags=clip.hashtags or default_hashtags,
                    start_sec=round(start_sec, 2),
                    end_sec=round(end_sec, 2),
                    progress=35,
                )
            self._broadcast_clip(clip_id)

        clip = self.db.get_clip(clip_id)
        assert clip is not None

        # Stage 2: Transcript, Animated ASS Captions & 0-2.5s Viral Hook Banner
        ass_path: Path | None = None
        transcript = clip.transcript
        if clip.captions_enabled:
            if not transcript:
                transcript = self._generate_transcript(raw_path, clip, settings)
                if transcript:
                    self.db.update_clip(clip_id, transcript=transcript)
                    clip = self.db.get_clip(clip_id)
                    assert clip is not None

        hook_text = (
            (clip.caption_hook or clip.thumbnail_hook or "").strip()
            if clip.hook_banner_enabled
            else ""
        )
        preset = (
            self.db.get_preset(clip.layout_preset_id)
            if clip.layout_preset_id
            else self.db.get_default_preset()
        ) or self.db.get_default_preset()

        if (clip.captions_enabled and transcript) or hook_text:
            ass_file = CAPTIONS_DIR / f"clip_{clip_id}.ass"
            ass_path = generate_ass_subtitles(
                transcript if clip.captions_enabled else [],
                ass_file,
                style=preset.caption_style,
                trim_offset_sec=clip.start_sec,
                clip_duration_sec=max(0.5, clip.end_sec - clip.start_sec),
                hook_banner_text=hook_text or None,
                hook_banner_duration_sec=settings.hook_banner_duration_sec,
            )

        # Stage 3: Hardware-Accelerated 9:16 Render (Intro Zoom/SFX + Reaction Facecam Zoom + Auto-Ducked BGM)
        self.db.update_clip(clip_id, status="rendering", progress=45)
        self._broadcast_clip(clip_id)

        # Detect loudest reaction peak inside trimmed window for Facecam Reaction Zoom-Punch
        reaction_peak_rel_sec: float | None = None
        if clip.reaction_zoom_enabled and info.has_audio:
            try:
                trim_len = max(1.0, clip.end_sec - clip.start_sec)
                peaks = detect_audio_hype_peaks(
                    raw_path,
                    max_peaks=6,
                    window_sec=min(8.0, trim_len),
                    min_separation_sec=max(2.0, trim_len * 0.2),
                )
                in_trim = [
                    p.peak_sec - clip.start_sec
                    for p in peaks
                    if (clip.start_sec + 1.4) <= p.peak_sec <= (clip.end_sec - 0.7)
                ]
                if in_trim:
                    reaction_peak_rel_sec = round(in_trim[0], 2)
            except Exception as exc:
                logger.debug("Reaction peak zoom lookup skipped: %s", exc)

        out_video = RENDERED_CLIPS_DIR / f"clip_{clip_id}_9x16.mp4"
        last_pct_sent = [45]

        def _on_render_pct(render_pct: int) -> None:
            mapped = 45 + int(render_pct * 0.5)
            if mapped >= last_pct_sent[0] + 5 or mapped >= 95:
                last_pct_sent[0] = mapped
                self.db.update_clip(clip_id, progress=mapped)
                self._broadcast_clip(clip_id)

        if clip.intro_effect_style is not None:
            intro_fx = clip.intro_effect_style.strip() or "none"
        elif clip.intro_effect_enabled:
            intro_fx = (
                settings.intro_effect_style
                if settings.intro_effect_style and settings.intro_effect_style != "none"
                else "zoom_flash"
            )
        else:
            intro_fx = "none"

        if clip.outro_effect_style is not None:
            outro_fx = clip.outro_effect_style.strip() or "none"
        elif settings.outro_effect_enabled:
            outro_fx = (
                settings.outro_effect_style
                if settings.outro_effect_style and settings.outro_effect_style != "none"
                else "none"
            )
        else:
            outro_fx = "none"

        if clip.intro_sfx_track is not None:
            chosen_intro_track = clip.intro_sfx_track.strip()
            intro_sfx = (
                resolve_intro_audio_path(chosen_intro_track)
                if chosen_intro_track and chosen_intro_track != "none"
                else None
            )
        elif clip.intro_sfx_enabled:
            sfx_preset = (
                settings.intro_sfx_preset
                if settings.intro_sfx_preset and settings.intro_sfx_preset != "none"
                else "esports_whoosh_pop"
            )
            intro_sfx = resolve_intro_audio_path(sfx_preset)
        else:
            intro_sfx = None

        if clip.outro_audio_track is not None:
            chosen_outro_track = clip.outro_audio_track.strip()
            outro_audio = (
                resolve_outro_audio_path(chosen_outro_track)
                if chosen_outro_track and chosen_outro_track != "none"
                else None
            )
        elif clip.outro_audio_enabled:
            outro_preset = (settings.outro_audio_track or "none").strip()
            outro_audio = (
                resolve_outro_audio_path(outro_preset)
                if outro_preset and outro_preset != "none"
                else None
            )
        else:
            outro_audio = None

        if clip.bgm_enabled:
            chosen_bgm = (clip.bgm_track or settings.bgm_track or "phonk_pulse").strip()
            if chosen_bgm == "none":
                chosen_bgm = "phonk_pulse"
            bgm_file = resolve_bgm_path(chosen_bgm)
        else:
            bgm_file = None

        # Emotion-matched cat meme stickers anchored right around the invoking caption word
        meme_stickers: list = []
        sticker_tmp_dir = TEMP_DIR / f"stickers_clip_{clip_id}"
        if (
            settings.meme_stickers_enabled
            and clip.meme_stickers_enabled
            and clip.captions_enabled
            and transcript
        ):
            try:
                shutil.rmtree(sticker_tmp_dir, ignore_errors=True)
                meme_stickers = plan_meme_stickers(
                    transcript,
                    library_dir=resolve_project_path(settings.meme_stickers_dir),
                    style=preset.caption_style,
                    trim_offset_sec=clip.start_sec,
                    clip_duration_sec=max(0.5, clip.end_sec - clip.start_sec),
                    sticker_height=max(70, min(260, int(settings.meme_sticker_size))),
                    min_gap_sec=max(0.5, float(settings.meme_sticker_min_gap_sec)),
                    max_stickers=max(1, int(settings.meme_sticker_max_per_clip)),
                    event_type=clip.event_type,
                    peak_rel_sec=(
                        clip.peak_moment_sec - clip.start_sec
                        if clip.peak_moment_sec is not None
                        else None
                    ),
                    seed=clip_id,
                    prepare_dir=sticker_tmp_dir,
                )
            except Exception as exc:
                logger.warning("Cat meme sticker planning skipped for clip #%d: %s", clip_id, exc)
                meme_stickers = []

        # Custom manual brand logos, images, and copyright watermarks
        prepared_overlays: list = []
        overlay_tmp_dir = TEMP_DIR / f"overlays_clip_{clip_id}"
        if clip.overlays:
            try:
                shutil.rmtree(overlay_tmp_dir, ignore_errors=True)
                prepared_overlays = prepare_video_overlays(
                    clip.overlays,
                    clip_duration_sec=max(0.5, clip.end_sec - clip.start_sec),
                    out_dir=overlay_tmp_dir,
                )
            except Exception as exc:
                logger.warning("Custom overlays skipped for clip #%d: %s", clip_id, exc)
                prepared_overlays = []

        try:
            render_vertical_clip(
                raw_path,
                out_video,
                preset,
                start_sec=clip.start_sec,
                end_sec=clip.end_sec,
                ass_path=ass_path,
                intro_effect_style=intro_fx,
                outro_effect_style=outro_fx,
                intro_sfx_path=intro_sfx,
                intro_audio_duration_sec=settings.intro_audio_duration_sec,
                intro_audio_volume=settings.intro_audio_volume,
                outro_audio_path=outro_audio,
                outro_audio_duration_sec=settings.outro_audio_duration_sec,
                outro_audio_volume=settings.outro_audio_volume,
                reaction_peak_rel_sec=reaction_peak_rel_sec,
                bgm_path=bgm_file,
                bgm_volume=settings.bgm_volume,
                meme_stickers=meme_stickers,
                custom_overlays=prepared_overlays,
                preferred_encoder=settings.preferred_encoder,
                output_fps=settings.output_fps,
                game_safe_priority=settings.game_safe_priority,
                on_progress=_on_render_pct,
            )
        finally:
            shutil.rmtree(sticker_tmp_dir, ignore_errors=True)
            shutil.rmtree(overlay_tmp_dir, ignore_errors=True)

        # Stage 4: Thumbnail (+ Optional Auto AI 9:16 Cover)
        thumb_path = THUMBS_DIR / f"clip_{clip_id}.jpg"
        mid_t = max(0.2, (clip.end_sec - clip.start_sec) * 0.45)
        extract_thumbnail(out_video, thumb_path, at_sec=mid_t)

        ai_cover_str = clip.ai_cover_path
        cover_int_id = clip.cover_interaction_id
        if (
            not render_only
            and settings.auto_generate_ai_cover
            and settings.gemini_api_key
            and clip.trigger_source != "simulation"
        ):
            try:
                peak_t = clip.start_sec + mid_t
                gp_frame, fc_frame = extract_clip_reference_frames(
                    raw_path, preset, at_sec=peak_t, out_dir=TEMP_DIR / f"cover_ref_{clip_id}"
                )
                cover_out = THUMBS_DIR / f"clip_{clip_id}_ai_cover.jpg"
                saved_cover, int_id, _prompt = generate_ai_thumbnail(
                    gameplay_frame_path=gp_frame,
                    facecam_frame_path=fc_frame,
                    output_path=cover_out,
                    hook_text=clip.thumbnail_hook or clip.caption_hook or "BHAI CLUTCH!",
                    aspect_ratio="9:16",
                    style_preset="esports_crimson",
                    language_style=settings.content_language_style,
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_image_model,
                )
                ai_cover_str = str(saved_cover)
                cover_int_id = int_id
            except Exception as exc:
                logger.warning("Auto AI cover generation skipped for clip #%d: %s", clip_id, exc)

        clip = self.db.update_clip(
            clip_id,
            rendered_path=str(out_video),
            thumbnail_path=str(thumb_path),
            ai_cover_path=ai_cover_str,
            cover_interaction_id=cover_int_id,
            status="ready",
            progress=100,
            error_message=None,
        )
        self._broadcast_clip(clip_id)

        # Stage 5: Optional Auto-Publish (never auto-publish simulated demo clips)
        if clip and not render_only and clip.trigger_source != "simulation":
            self._maybe_auto_publish(clip, settings)

    def _generate_transcript(self, raw_path: Path, clip: ClipRecord, settings) -> list[CaptionSegment]:
        engine = settings.default_caption_engine
        if engine == "off":
            return []

        if clip.trigger_source == "simulation":
            return [
                CaptionSegment(start=0.5, end=2.5, text="HOLD ON WATCH THIS"),
                CaptionSegment(start=3.0, end=5.5, text="ONE TWO THREE FOUR K!"),
                CaptionSegment(start=6.0, end=8.8, text="NO WAY WHAT A CLUTCH!"),
            ]

        if engine in {"auto", "whisper"}:
            try:
                return transcribe_with_faster_whisper(
                    raw_path,
                    language_style=settings.content_language_style,
                    start_sec=clip.start_sec,
                    end_sec=clip.end_sec if clip.end_sec > clip.start_sec else None,
                )
            except ImportError:
                logger.info("faster-whisper not installed; trying Gemini transcription fallback")
            except Exception as exc:
                logger.warning("faster-whisper transcription failed: %s", exc)

        if engine in {"auto", "gemini"} and settings.gemini_api_key:
            proxy_path = TEMP_DIR / f"caption_proxy_{clip.id}.mp4"
            try:
                dur = (
                    max(1.0, clip.end_sec - clip.start_sec)
                    if clip.end_sec > clip.start_sec
                    else None
                )
                extract_analysis_proxy(
                    raw_path,
                    proxy_path,
                    start_sec=clip.start_sec,
                    duration_sec=dur,
                )
                segs = transcribe_clip_with_gemini(
                    proxy_path,
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_model,
                    language_style=settings.content_language_style,
                )
                # Offset Gemini timestamps from trimmed proxy back into source coordinates
                return [
                    CaptionSegment(
                        start=round(s.start + clip.start_sec, 3),
                        end=round(s.end + clip.start_sec, 3),
                        text=s.text,
                    )
                    for s in segs
                ]
            except Exception as exc:
                logger.warning("Gemini transcription skipped: %s", exc)
            finally:
                proxy_path.unlink(missing_ok=True)

        return []

    def _maybe_auto_publish(self, clip: ClipRecord, settings) -> None:
        platforms: list[str] = []
        if settings.youtube_auto_publish and clip.hype_score >= settings.youtube_auto_publish_min_hype:
            platforms.append("youtube")
        if settings.instagram_auto_publish and clip.hype_score >= settings.instagram_auto_publish_min_hype:
            platforms.append("instagram")
        if not platforms or not clip.rendered_path:
            return

        self.db.update_clip(clip.id, status="publishing")
        self._broadcast_clip(clip.id)
        any_published = False

        cover_file = (
            clip.ai_cover_path
            if clip.use_ai_cover and clip.ai_cover_path and Path(clip.ai_cover_path).exists()
            else None
        )

        if "youtube" in platforms:
            try:
                res = upload_youtube_short(
                    video_path=clip.rendered_path,
                    title=clip.title,
                    description=clip.description,
                    hashtags=clip.hashtags,
                    privacy_status=settings.youtube_default_privacy,
                    thumbnail_path=cover_file,
                )
                self.db.record_upload_quota("youtube")
                self.db.update_clip(
                    clip.id,
                    youtube_video_id=res["video_id"],
                    youtube_url=res["url"],
                    youtube_status="published",
                )
                any_published = True
            except Exception as exc:
                logger.warning("Auto-publish YouTube failed for clip #%d: %s", clip.id, exc)
                self.db.update_clip(clip.id, youtube_status=f"failed: {exc}")

        if "instagram" in platforms:
            try:
                res = publish_instagram_reel(
                    video_path=clip.rendered_path,
                    caption=f"{clip.title}\n\n{clip.description}".strip(),
                    hashtags=clip.hashtags,
                    settings=settings,
                    stager=self.stager,
                    cover_path=cover_file,
                )
                self.db.record_upload_quota("instagram")
                self.db.update_clip(
                    clip.id,
                    instagram_media_id=res["media_id"],
                    instagram_url=res["url"],
                    instagram_status="published",
                )
                any_published = True
            except Exception as exc:
                logger.warning("Auto-publish Instagram failed for clip #%d: %s", clip.id, exc)
                self.db.update_clip(clip.id, instagram_status=f"failed: {exc}")

        updated_clip = self.db.update_clip(clip.id, status="published" if any_published else "ready")
        self._broadcast_clip(clip.id)

        if any_published and updated_clip and settings.discord_auto_drop_enabled and settings.discord_webhook_url.strip():
            try:
                send_discord_clip_drop(
                    settings.discord_webhook_url,
                    updated_clip,
                    role_ping=settings.discord_role_ping,
                )
            except Exception as exc:
                logger.warning("Discord auto-drop failed for clip #%d: %s", clip.id, exc)
