"""Hardware-accelerated 9:16 FFmpeg vertical video compositor (RTX 3080 NVENC + CPU fallback)."""

from __future__ import annotations

import functools
import json
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from ..config import LOW_PRIORITY_NO_WINDOW_FLAGS, NO_WINDOW_FLAGS
from ..models import LayoutPreset, NormalizedRect
from .meme_stickers import StickerPlacement
from .overlays import PreparedOverlay

logger = logging.getLogger(__name__)

TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920


@dataclass
class MediaInfo:
    width: int
    height: int
    duration_sec: float
    fps: float
    has_audio: bool
    video_codec: str = ""


def _even(val: int, minimum: int = 2) -> int:
    v = max(minimum, int(val))
    return v if v % 2 == 0 else v - 1


def _rect_to_pixels(rect: NormalizedRect, src_w: int, src_h: int) -> tuple[int, int, int, int]:
    """Convert normalized [0..1] rectangle to clamped, even pixel (w, h, x, y)."""
    x = max(0, min(src_w - 2, int(round(rect.x * src_w))))
    y = max(0, min(src_h - 2, int(round(rect.y * src_h))))
    w = _even(min(src_w - x, max(2, int(round(rect.w * src_w)))))
    h = _even(min(src_h - y, max(2, int(round(rect.h * src_h)))))
    if x + w > src_w:
        x = max(0, src_w - w)
    if y + h > src_h:
        y = max(0, src_h - h)
    return w, h, x, y


def probe_media(media_path: str | Path) -> MediaInfo:
    """Inspect media dimensions, fps, duration, and audio presence using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(media_path),
    ]
    res = subprocess.run(
        cmd, capture_output=True, text=True, check=True, creationflags=NO_WINDOW_FLAGS
    )
    data = json.loads(res.stdout)

    video_stream = None
    has_audio = False
    for st in data.get("streams", []):
        if st.get("codec_type") == "video" and video_stream is None:
            video_stream = st
        elif st.get("codec_type") == "audio":
            has_audio = True

    if not video_stream:
        raise RuntimeError(f"No video stream found in {media_path}")

    width = int(video_stream["width"])
    height = int(video_stream["height"])
    fps_str = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or "60/1"
    if "/" in fps_str:
        num, den = fps_str.split("/", 1)
        fps = float(num) / max(float(den), 1.0)
    else:
        fps = float(fps_str)

    duration = float(data.get("format", {}).get("duration") or video_stream.get("duration") or 0.0)
    return MediaInfo(
        width=width,
        height=height,
        duration_sec=round(duration, 3),
        fps=round(fps, 2),
        has_audio=has_audio,
        video_codec=str(video_stream.get("codec_name", "")),
    )


@functools.lru_cache(maxsize=8)
def detect_available_encoder(preferred: str = "h264_nvenc") -> str:
    """Return preferred encoder if available in FFmpeg (cached once), else fallback to libx264."""
    try:
        res = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            check=True,
            creationflags=NO_WINDOW_FLAGS,
        )
        if preferred in res.stdout:
            return preferred
    except Exception:
        pass
    return "libx264"


def _cam_reaction_zoom_filter(cam_w: int, cam_h: int, reaction_rel_sec: float | None) -> str:
    """
    Build a smooth 0.9s Facecam Reaction Zoom-Punch (1.00x -> 1.24x -> 1.00x)
    centered on the streamer's loudest reaction peak.
    """
    if reaction_rel_sec is None or reaction_rel_sec < 1.2:
        return ""
    rt = round(float(reaction_rel_sec), 3)
    z_start = round(max(0.8, rt - 0.15), 3)
    z_end = round(rt + 0.75, 3)
    z_dur = round(z_end - z_start, 3)
    z_expr = f"(1+0.24*if(between(t,{z_start},{z_end}),max(0,sin(PI*(t-{z_start})/{z_dur})),0))"
    return (
        f",scale=w='max({cam_w},ceil({cam_w}*{z_expr}/2)*2)':h='max({cam_h},ceil({cam_h}*{z_expr}/2)*2)':eval=frame,"
        f"crop={cam_w}:{cam_h}:(iw-{cam_w})/2:(ih-{cam_h})/2"
    )


def build_filter_complex(
    preset: LayoutPreset,
    src_w: int,
    src_h: int,
    *,
    ass_filename: str | None = None,
    intro_effect_style: str = "zoom_flash",
    reaction_peak_rel_sec: float | None = None,
    meme_stickers: Sequence[tuple[int, StickerPlacement]] = (),
    custom_overlays: Sequence[tuple[int, PreparedOverlay]] = (),
) -> tuple[str, str]:
    """
    Construct the FFmpeg filter_complex graph mapping a 16:9 stream frame into 1080x1920.
    Returns (filter_complex_string, output_video_label).
    """
    fc_w, fc_h, fc_x, fc_y = _rect_to_pixels(preset.facecam_rect, src_w, src_h)
    gp_w, gp_h, gp_x, gp_y = _rect_to_pixels(preset.gameplay_rect, src_w, src_h)

    filters: list[str] = []
    killfeed_y_default = 630

    if preset.template_type == "split_stacked":
        cam_h = _even(int(TARGET_HEIGHT * preset.facecam_ratio))
        game_h = TARGET_HEIGHT - cam_h
        killfeed_y_default = cam_h + 18
        cam_zoom = _cam_reaction_zoom_filter(TARGET_WIDTH, cam_h, reaction_peak_rel_sec)

        filters.append(
            f"[0:v]crop={fc_w}:{fc_h}:{fc_x}:{fc_y},"
            f"scale={TARGET_WIDTH}:{cam_h}:force_original_aspect_ratio=increase,"
            f"crop={TARGET_WIDTH}:{cam_h}{cam_zoom},setsar=1[cam]"
        )
        filters.append(
            f"[0:v]crop={gp_w}:{gp_h}:{gp_x}:{gp_y},"
            f"scale={TARGET_WIDTH}:{game_h}:force_original_aspect_ratio=increase,"
            f"crop={TARGET_WIDTH}:{game_h},setsar=1[game]"
        )
        filters.append(
            f"[cam][game]vstack=inputs=2,"
            f"drawbox=x=0:y={cam_h - 3}:w={TARGET_WIDTH}:h=6:color=0xFF4655@0.9:t=fill[base]"
        )
        current_label = "base"

    elif preset.template_type == "fullscreen_pip":
        pip_w = _even(int(TARGET_WIDTH * preset.pip_scale))
        aspect = fc_h / max(fc_w, 1)
        pip_h = _even(min(540, max(160, int(pip_w * aspect))))
        killfeed_y_default = pip_h + 110
        cam_zoom = _cam_reaction_zoom_filter(pip_w, pip_h, reaction_peak_rel_sec)

        if preset.pip_position == "top_left":
            pip_x = "36"
        elif preset.pip_position == "top_right":
            pip_x = "W-w-36"
        else:
            pip_x = "(W-w)/2"
        pip_y = "76"

        filters.append(
            f"[0:v]crop={gp_w}:{gp_h}:{gp_x}:{gp_y},"
            f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={TARGET_WIDTH}:{TARGET_HEIGHT},setsar=1[game]"
        )
        filters.append(
            f"[0:v]crop={fc_w}:{fc_h}:{fc_x}:{fc_y},"
            f"scale={pip_w}:{pip_h}:force_original_aspect_ratio=increase,"
            f"crop={pip_w}:{pip_h}{cam_zoom},"
            f"pad=iw+8:ih+8:4:4:color=0xFF4655@0.95,setsar=1[cam]"
        )
        filters.append(f"[game][cam]overlay={pip_x}:{pip_y}[base]")
        current_label = "base"

    else:  # blurred_backdrop
        cam_w = 660
        cam_h = _even(int(cam_w * (fc_h / max(fc_w, 1))))
        cam_h = min(460, max(240, cam_h))
        killfeed_y_default = 1280
        cam_zoom = _cam_reaction_zoom_filter(cam_w, cam_h, reaction_peak_rel_sec)

        filters.append(
            f"[0:v]scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={TARGET_WIDTH}:{TARGET_HEIGHT},gblur=sigma=28,eq=brightness=-0.12,setsar=1[bg]"
        )
        filters.append(
            f"[0:v]crop={gp_w}:{gp_h}:{gp_x}:{gp_y},scale={TARGET_WIDTH}:-2,setsar=1[game]"
        )
        filters.append(
            f"[0:v]crop={fc_w}:{fc_h}:{fc_x}:{fc_y},"
            f"scale={cam_w}:{cam_h}:force_original_aspect_ratio=increase,"
            f"crop={cam_w}:{cam_h}{cam_zoom},"
            f"pad=iw+8:ih+8:4:4:color=0xFF4655@0.95,setsar=1[cam]"
        )
        filters.append("[bg][game]overlay=(W-w)/2:(H-h)/2+80[bg_game]")
        filters.append("[bg_game][cam]overlay=(W-w)/2:130[base]")
        current_label = "base"

    # Optional Valorant Killfeed overlay pinned cleanly in mobile safe zone
    if preset.killfeed_enabled and preset.killfeed_rect is not None:
        kf_w, kf_h, kf_x, kf_y = _rect_to_pixels(preset.killfeed_rect, src_w, src_h)
        filters.append(
            f"[0:v]crop={kf_w}:{kf_h}:{kf_x}:{kf_y},"
            f"scale=420:-2,"
            f"pad=iw+12:ih+12:6:6:color=0x0B0E14@0.75,setsar=1[kf]"
        )
        filters.append(f"[{current_label}][kf]overlay=W-w-24:{killfeed_y_default}[with_kf]")
        current_label = "with_kf"

    # Optional Attention-Grabbing Intro Effect (first 0.45s smooth punch-zoom + impact flash)
    if intro_effect_style in {"zoom_flash", "zoom_punch"}:
        filters.append(
            f"[{current_label}]"
            f"scale=w='max({TARGET_WIDTH},ceil({TARGET_WIDTH}*(1+0.26*pow(max(0,1-t/0.45),2))/2)*2)':"
            f"h='max({TARGET_HEIGHT},ceil({TARGET_HEIGHT}*(1+0.26*pow(max(0,1-t/0.45),2))/2)*2)':eval=frame,"
            f"crop={TARGET_WIDTH}:{TARGET_HEIGHT}:(iw-{TARGET_WIDTH})/2:(ih-{TARGET_HEIGHT})/2"
            f"[intro_z]"
        )
        current_label = "intro_z"

    if intro_effect_style in {"zoom_flash", "flash_pop"}:
        filters.append(
            f"[{current_label}]"
            f"eq=brightness='0.22*pow(max(0,1-t/0.22),2)':"
            f"contrast='1+0.26*pow(max(0,1-t/0.28),2)':eval=frame"
            f"[intro_fx]"
        )
        current_label = "intro_fx"

    # Emotion-matched cat meme stickers anchored right around the invoking caption word
    for n, (input_idx, st) in enumerate(meme_stickers):
        dur = max(0.3, st.end - st.start)
        fade_out_st = max(0.0, dur - 0.16)
        if st.pre_rendered:
            # Already Lanczos-resized to compact bounds with shy matte contrast outline
            filters.append(
                f"[{input_idx}:v]format=rgba,"
                f"fade=t=in:st=0:d=0.12:alpha=1,fade=t=out:st={fade_out_st:.3f}:d=0.16:alpha=1,"
                f"setpts=PTS-STARTPTS+{st.start:.3f}/TB[meme{n}]"
            )
        elif st.has_alpha:
            max_w = _even(st.width if st.width > 0 else int(round(st.height * 0.96)))
            max_h = _even(st.height)
            filters.append(
                f"[{input_idx}:v]scale=w={max_w}:h={max_h}:force_original_aspect_ratio=decrease,"
                f"format=rgba,"
                f"fade=t=in:st=0:d=0.12:alpha=1,fade=t=out:st={fade_out_st:.3f}:d=0.16:alpha=1,"
                f"setpts=PTS-STARTPTS+{st.start:.3f}/TB[meme{n}]"
            )
        else:
            max_w = _even(max(32, (st.width if st.width > 0 else int(round(st.height * 0.96))) - 8))
            max_h = _even(max(32, st.height - 8))
            filters.append(
                f"[{input_idx}:v]scale=w={max_w}:h={max_h}:force_original_aspect_ratio=decrease,"
                f"format=rgba,pad=iw+8:ih+8:4:4:color=0xE8ECF2@0.76,"
                f"fade=t=in:st=0:d=0.12:alpha=1,fade=t=out:st={fade_out_st:.3f}:d=0.16:alpha=1,"
                f"setpts=PTS-STARTPTS+{st.start:.3f}/TB[meme{n}]"
            )
        filters.append(
            f"[{current_label}][meme{n}]overlay=x={st.x}:y={st.y}:eof_action=pass:"
            f"enable='between(t,{st.start:.3f},{st.end:.3f})'[with_meme{n}]"
        )
        current_label = f"with_meme{n}"

    # Burn in ASS animated captions (cwd is set to ass_path.parent so filename has no colons)
    if ass_filename:
        safe_name = ass_filename.replace("'", r"\'")
        filters.append(f"[{current_label}]ass='{safe_name}'[with_ass]")
        current_label = "with_ass"

    # Burn in manual brand logos, images, and copyright watermarks ON TOP of captions
    for m, (input_idx, ov) in enumerate(custom_overlays):
        filters.append(f"[{input_idx}:v]format=rgba[ov{m}]")
        if ov.start is not None or ov.end is not None:
            s_t = ov.start if ov.start is not None else 0.0
            if ov.end is not None:
                enable_clause = f":enable='between(t,{s_t:.3f},{ov.end:.3f})'"
            else:
                enable_clause = f":enable='gte(t,{s_t:.3f})'"
        else:
            enable_clause = ""
        filters.append(
            f"[{current_label}][ov{m}]overlay=x={ov.x}:y={ov.y}:eof_action=repeat{enable_clause}[with_ov{m}]"
        )
        current_label = f"with_ov{m}"

    filters.append(f"[{current_label}]format=yuv420p[vout]")
    current_label = "vout"

    return ";".join(filters), current_label


def render_vertical_clip(
    input_path: str | Path,
    output_path: str | Path,
    preset: LayoutPreset,
    *,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    ass_path: str | Path | None = None,
    intro_effect_style: str = "zoom_flash",
    intro_sfx_path: str | Path | None = None,
    reaction_peak_rel_sec: float | None = None,
    bgm_path: str | Path | None = None,
    bgm_volume: float = 0.18,
    meme_stickers: Sequence[StickerPlacement] = (),
    custom_overlays: Sequence[PreparedOverlay] = (),
    preferred_encoder: str = "h264_nvenc",
    output_fps: int = 60,
    game_safe_priority: bool = True,
    on_progress: Callable[[int], None] | None = None,
) -> Path:
    """
    Render a trimmed 1080x1920 vertical MP4 using RTX 3080 NVENC (with libx264 fallback),
    optional split-second intro zoom/flash, Facecam reaction zoom-punch, catchy opening SFX,
    sidechain auto-ducked hype BGM, Viral Hook Banner, and animated captions.
    """
    input_path = Path(input_path).resolve()
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    info = probe_media(input_path)
    trim_start = max(0.0, float(start_sec))
    if end_sec is not None and end_sec > trim_start:
        trim_duration = min(info.duration_sec - trim_start, end_sec - trim_start)
    else:
        trim_duration = max(0.5, info.duration_sec - trim_start)
    trim_duration = max(0.5, trim_duration)

    ass_resolved = Path(ass_path).resolve() if ass_path and Path(ass_path).exists() else None
    ass_filename = ass_resolved.name if ass_resolved else None
    cwd = str(ass_resolved.parent) if ass_resolved else None

    sfx_resolved = (
        Path(intro_sfx_path).resolve()
        if intro_sfx_path and Path(intro_sfx_path).exists()
        else None
    )
    bgm_resolved = (
        Path(bgm_path).resolve()
        if bgm_path and Path(bgm_path).exists()
        else None
    )

    valid_reaction_sec = (
        reaction_peak_rel_sec
        if (reaction_peak_rel_sec is not None and 1.2 <= reaction_peak_rel_sec <= trim_duration - 0.6)
        else None
    )

    # Track extra input indices cleanly (0=main video, optional sfx, optional looped bgm, stickers)
    next_input_idx = 1
    sfx_idx: int | None = None
    bgm_idx: int | None = None
    if sfx_resolved:
        sfx_idx = next_input_idx
        next_input_idx += 1
    if bgm_resolved:
        bgm_idx = next_input_idx
        next_input_idx += 1
    sticker_inputs: list[tuple[int, StickerPlacement]] = []
    for st in meme_stickers:
        if st.path.exists() and st.start < trim_duration:
            sticker_inputs.append((next_input_idx, st))
            next_input_idx += 1
    overlay_inputs: list[tuple[int, PreparedOverlay]] = []
    for ov in custom_overlays:
        if ov.path.exists() and (ov.start is None or ov.start < trim_duration):
            overlay_inputs.append((next_input_idx, ov))
            next_input_idx += 1

    filter_complex, v_label = build_filter_complex(
        preset,
        info.width,
        info.height,
        ass_filename=ass_filename,
        intro_effect_style=intro_effect_style,
        reaction_peak_rel_sec=valid_reaction_sec,
        meme_stickers=sticker_inputs,
        custom_overlays=overlay_inputs,
    )

    # Build audio graph supporting: main clip audio + intro SFX + sidechain auto-ducked BGM
    audio_map_label: str | None = None
    safe_bgm_vol = max(0.03, min(0.65, float(bgm_volume)))
    fade_out_st = max(0.0, trim_duration - 0.8)

    if info.has_audio and (sfx_idx is not None or bgm_idx is not None):
        audio_parts: list[str] = []
        mix_inputs: list[str] = []

        if bgm_idx is not None:
            # Split normalized voice/game audio into mix path + vocal-band sidechain detector
            audio_parts.append(
                "[0:a:0]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo,"
                "asplit=2[main_mix][main_sc]"
            )
            audio_parts.append("[main_sc]highpass=f=220,lowpass=f=3600[voice_sc]")
            audio_parts.append(
                f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"atrim=0:{trim_duration:.3f},asetpts=PTS-STARTPTS,"
                f"volume={safe_bgm_vol:.3f},"
                f"afade=t=in:st=0:d=0.5,afade=t=out:st={fade_out_st:.3f}:d=0.7[bgm_bed]"
            )
            audio_parts.append(
                "[bgm_bed][voice_sc]sidechaincompress=threshold=0.025:ratio=6:attack=25:release=320:makeup=1[bgm_ducked]"
            )
            mix_inputs.extend(["[main_mix]", "[bgm_ducked]"])
        else:
            audio_parts.append(
                "[0:a:0]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo[main_mix]"
            )
            mix_inputs.append("[main_mix]")

        if sfx_idx is not None:
            audio_parts.append(
                f"[{sfx_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.88,apad[sfx_a]"
            )
            mix_inputs.append("[sfx_a]")

        audio_parts.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:"
            "dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]"
        )
        filter_complex += ";" + ";".join(audio_parts)
        audio_map_label = "[aout]"
    elif (not info.has_audio) and (sfx_idx is not None or bgm_idx is not None):
        audio_parts = []
        mix_inputs = []
        if bgm_idx is not None:
            audio_parts.append(
                f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"atrim=0:{trim_duration:.3f},asetpts=PTS-STARTPTS,"
                f"volume={safe_bgm_vol:.3f},afade=t=out:st={fade_out_st:.3f}:d=0.7[bgm_only]"
            )
            mix_inputs.append("[bgm_only]")
        if sfx_idx is not None:
            audio_parts.append(
                f"[{sfx_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"apad=whole_dur={trim_duration:.3f}[sfx_only]"
            )
            mix_inputs.append("[sfx_only]")
        if len(mix_inputs) == 1:
            audio_parts.append(f"{mix_inputs[0]}alimiter=limit=0.95[aout]")
        else:
            audio_parts.append(
                f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:"
                "dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]"
            )
        filter_complex += ";" + ";".join(audio_parts)
        audio_map_label = "[aout]"

    encoder = detect_available_encoder(preferred_encoder)
    encoders_to_try = [encoder] + (["libx264"] if encoder != "libx264" else [])
    last_error = ""

    for enc in encoders_to_try:
        cmd: list[str] = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-ss",
            f"{trim_start:.3f}",
            "-t",
            f"{trim_duration:.3f}",
            "-i",
            str(input_path),
        ]
        if sfx_resolved:
            cmd.extend(["-i", str(sfx_resolved)])
        if bgm_resolved:
            cmd.extend(["-stream_loop", "-1", "-i", str(bgm_resolved)])
        for _idx, st in sticker_inputs:
            cmd.extend(
                ["-loop", "1", "-framerate", "30", "-t", f"{max(0.3, st.end - st.start):.3f}",
                 "-i", str(st.path.resolve())]
            )
        for _idx, ov in overlay_inputs:
            cmd.extend(["-i", str(ov.path.resolve())])

        cmd.extend(
            [
                "-filter_complex",
                filter_complex,
                "-map",
                f"[{v_label}]",
            ]
        )

        if audio_map_label:
            cmd.extend(
                [
                    "-map",
                    audio_map_label,
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "48000",
                ]
            )
        elif info.has_audio:
            cmd.extend(
                [
                    "-map",
                    "0:a:0",
                    "-af",
                    "loudnorm=I=-14:TP=-1.5:LRA=11",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "48000",
                ]
            )
        else:
            cmd.append("-an")

        cmd.extend(["-r", str(output_fps), "-pix_fmt", "yuv420p"])

        if enc == "h264_nvenc":
            cmd.extend(
                [
                    "-c:v",
                    "h264_nvenc",
                    "-preset",
                    "p4",
                    "-rc",
                    "vbr",
                    "-cq",
                    "21",
                    "-b:v",
                    "10M",
                    "-maxrate",
                    "14M",
                ]
            )
        else:
            cmd.extend(
                [
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "20",
                ]
            )

        cmd.extend(["-movflags", "+faststart", "-progress", "pipe:1", str(output_path)])

        creationflags = (
            LOW_PRIORITY_NO_WINDOW_FLAGS
            if game_safe_priority
            else NO_WINDOW_FLAGS
        )

        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=creationflags,
        )

        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_us=") and on_progress:
                try:
                    us = int(line.split("=", 1)[1])
                    pct = int(min(99, max(1, (us / 1_000_000.0) / trim_duration * 100)))
                    on_progress(pct)
                except ValueError:
                    pass

        stderr_text = proc.stderr.read() if proc.stderr else ""
        ret = proc.wait()
        if ret == 0 and output_path.exists() and output_path.stat().st_size > 0:
            if on_progress:
                on_progress(100)
            return output_path

        last_error = f"[{enc}] exit={ret}: {stderr_text.strip()}"
        logger.warning("FFmpeg render attempt failed: %s", last_error)

    raise RuntimeError(f"Vertical render failed: {last_error}")


def extract_thumbnail(
    video_path: str | Path,
    thumb_path: str | Path,
    *,
    at_sec: float = 1.0,
    width: int = 540,
) -> Path:
    """Extract a crisp JPEG thumbnail from a video."""
    thumb_path = Path(thumb_path).resolve()
    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, at_sec):.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        f"scale={width}:-2",
        "-q:v",
        "3",
        str(thumb_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, creationflags=NO_WINDOW_FLAGS)
    return thumb_path


def extract_analysis_proxy(
    video_path: str | Path,
    proxy_path: str | Path,
    *,
    start_sec: float = 0.0,
    duration_sec: float | None = None,
) -> Path:
    """Create a tiny 480p 2fps MP4 proxy for fast, low-bandwidth Gemini multimodal analysis."""
    proxy_path = Path(proxy_path).resolve()
    proxy_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start_sec):.2f}",
    ]
    if duration_sec and duration_sec > 0:
        cmd.extend(["-t", f"{duration_sec:.2f}"])
    cmd.extend(
        [
            "-i",
            str(video_path),
            "-vf",
            "scale=854:-2,fps=2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "30",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-ac",
            "1",
            str(proxy_path),
        ]
    )
    subprocess.run(cmd, check=True, capture_output=True, creationflags=NO_WINDOW_FLAGS)
    return proxy_path


def generate_synthetic_valorant_clip(output_path: str | Path, duration_sec: float = 10.0) -> Path:
    """
    Generate a realistic 1920x1080 60fps test clip simulating:
      - Valorant gameplay arena + crosshair center
      - Streamer facecam box in bottom-left
      - Valorant killfeed box in top-right
      - Ambient audio with an unmistakable loudness spike in the middle (for audio-peak tests)
    """
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    mid_start = max(1.0, duration_sec * 0.4)
    mid_end = min(duration_sec - 1.0, duration_sec * 0.7)

    vf = (
        "testsrc2=size=1920x1080:rate=60,"
        # Dark tactical tint overlay
        "eq=brightness=-0.12:saturation=1.15,"
        # Center crosshair bars
        "drawbox=x=956:y=516:w=8:h=48:color=0x00FFAA@0.95:t=fill,"
        "drawbox=x=936:y=536:w=48:h=8:color=0x00FFAA@0.95:t=fill,"
        # Simulated Facecam bottom-left (x=0.015..0.255, y=0.68..0.96)
        "drawbox=x=28:y=734:w=460:h=302:color=0x162238@0.95:t=fill,"
        "drawbox=x=28:y=734:w=460:h=302:color=0x00E5FF@0.95:t=6,"
        "drawbox=x=208:y=800:w=100:h=100:color=0xFFD2A6@0.95:t=fill,"
        "drawbox=x=168:y=910:w=180:h=110:color=0xFF4655@0.95:t=fill,"
        # Simulated Valorant Killfeed top-right (x=0.74..0.99, y=0.04..0.26)
        "drawbox=x=1420:y=44:w=472:h=52:color=0xFF4655@0.90:t=fill,"
        "drawbox=x=1420:y=108:w=472:h=52:color=0xFF4655@0.85:t=fill,"
        "drawbox=x=1420:y=172:w=472:h=52:color=0x22C55E@0.85:t=fill"
    )
    af = (
        f"aevalsrc='(0.05*sin(2*PI*220*t)) + "
        f"(between(t,{mid_start:.2f},{mid_end:.2f})*0.65*sin(2*PI*520*t))':s=48000:d={duration_sec:.2f}"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-t",
        f"{duration_sec:.2f}",
        "-i",
        vf,
        "-f",
        "lavfi",
        "-t",
        f"{duration_sec:.2f}",
        "-i",
        af,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(output_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, creationflags=NO_WINDOW_FLAGS)
    return output_path
