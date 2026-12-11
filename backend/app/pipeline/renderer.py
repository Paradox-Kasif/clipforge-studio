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

INTRO_TRANSITIONS: list[dict[str, str]] = [
    {"id": "none", "label": "None (Direct Cut)", "description": "No opening visual transition."},
    {"id": "zoom_flash", "label": "Punch Zoom + Impact Flash (0.45s)", "description": "Fast punch-in zoom with crisp brightness flash."},
    {"id": "zoom_punch", "label": "Smooth Punch Zoom In (0.45s)", "description": "Elastic zoom-in without flash."},
    {"id": "flash_pop", "label": "Impact Flash Pop (0.28s)", "description": "Quick high-contrast impact flash."},
    {"id": "zoom_out_drop", "label": "Zoom-Out Slam (0.42s)", "description": "Starts zoomed in 1.38x and slams back to full frame."},
    {"id": "fade_black", "label": "Cinematic Fade from Black (0.55s)", "description": "Clean fade-in from obsidian black."},
    {"id": "fade_white", "label": "Flashbang Fade from White (0.45s)", "description": "Valorant flashbang white-out into gameplay."},
    {"id": "blur_snap", "label": "Focus Blur Snap-In (0.45s)", "description": "Starts softly blurred and snaps razor-sharp."},
    {"id": "glitch_rgb", "label": "RGB Glitch Split (0.38s)", "description": "Chromatic RGB split glitch cut into the play."},
    {"id": "slide_up", "label": "Slide Up Reveal (0.40s)", "description": "Snappy upward frame slide entrance."},
    {"id": "whip_pan_left", "label": "Whip Pan Horizontal (0.35s)", "description": "Fast esports horizontal whip-in."},
    {"id": "cinema_bars", "label": "Cinema Letterbox Open (0.55s)", "description": "Top & bottom letterbox bars retract open."},
]

OUTRO_TRANSITIONS: list[dict[str, str]] = [
    {"id": "none", "label": "None (Direct Cut)", "description": "End clip cleanly with no outro transition."},
    {"id": "fade_black", "label": "Cinematic Fade to Black (0.65s)", "description": "Smooth fade to black at the end of the clip."},
    {"id": "fade_white", "label": "Flash Out to White (0.45s)", "description": "Quick flashbang white-out finish."},
    {"id": "zoom_fade_black", "label": "Zoom-In + Fade to Black (0.70s)", "description": "Subtle push-in zoom while fading to black."},
    {"id": "blur_fade", "label": "Cinematic Blur & Fade Out (0.75s)", "description": "Dreamy focus blur into a dark fade-out."},
    {"id": "glitch_out", "label": "RGB Glitch Cut-Out (0.45s)", "description": "Chromatic RGB split glitch into black cut."},
    {"id": "cinema_bars_close", "label": "Cinema Letterbox Close (0.60s)", "description": "Letterbox bars close in with a clean fade."},
]

VALID_INTRO_TRANSITIONS = {t["id"] for t in INTRO_TRANSITIONS}
VALID_OUTRO_TRANSITIONS = {t["id"] for t in OUTRO_TRANSITIONS}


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


def probe_audio_duration(audio_path: str | Path, default_sec: float = 3.0) -> float:
    """Inspect duration (seconds) of an audio file using ffprobe."""
    try:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
        res = subprocess.run(
            cmd, capture_output=True, text=True, check=True, creationflags=NO_WINDOW_FLAGS
        )
        val = float((res.stdout or "").strip())
        if val > 0.05:
            return round(val, 3)
    except Exception:
        pass
    return default_sec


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
    outro_effect_style: str = "none",
    clip_duration_sec: float | None = None,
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

    # Optional Attention-Grabbing Intro Transition
    intro_style = (intro_effect_style or "none").strip()
    if intro_style in {"zoom_flash", "zoom_punch"}:
        filters.append(
            f"[{current_label}]"
            f"scale=w='max({TARGET_WIDTH},ceil({TARGET_WIDTH}*(1+0.26*pow(max(0,1-t/0.45),2))/2)*2)':"
            f"h='max({TARGET_HEIGHT},ceil({TARGET_HEIGHT}*(1+0.26*pow(max(0,1-t/0.45),2))/2)*2)':eval=frame,"
            f"crop={TARGET_WIDTH}:{TARGET_HEIGHT}:(iw-{TARGET_WIDTH})/2:(ih-{TARGET_HEIGHT})/2"
            f"[intro_z]"
        )
        current_label = "intro_z"

    if intro_style in {"zoom_flash", "flash_pop"}:
        filters.append(
            f"[{current_label}]"
            f"eq=brightness='0.22*pow(max(0,1-t/0.22),2)':"
            f"contrast='1+0.26*pow(max(0,1-t/0.28),2)':eval=frame"
            f"[intro_fx]"
        )
        current_label = "intro_fx"
    elif intro_style == "zoom_out_drop":
        filters.append(
            f"[{current_label}]"
            f"scale=w='max({TARGET_WIDTH},ceil({TARGET_WIDTH}*(1+0.38*pow(max(0,1-t/0.42),3))/2)*2)':"
            f"h='max({TARGET_HEIGHT},ceil({TARGET_HEIGHT}*(1+0.38*pow(max(0,1-t/0.42),3))/2)*2)':eval=frame,"
            f"crop={TARGET_WIDTH}:{TARGET_HEIGHT}:(iw-{TARGET_WIDTH})/2:(ih-{TARGET_HEIGHT})/2,"
            f"eq=brightness='0.14*pow(max(0,1-t/0.18),2)':eval=frame"
            f"[intro_zd]"
        )
        current_label = "intro_zd"
    elif intro_style == "fade_black":
        filters.append(f"[{current_label}]fade=t=in:st=0:d=0.55[intro_fb]")
        current_label = "intro_fb"
    elif intro_style == "fade_white":
        filters.append(f"[{current_label}]fade=t=in:st=0:d=0.45:color=white[intro_fw]")
        current_label = "intro_fw"
    elif intro_style == "blur_snap":
        filters.append(f"[{current_label}]split=2[bs_sharp][bs_src]")
        filters.append(
            "[bs_src]gblur=sigma=20:enable='lt(t,0.48)',format=rgba,"
            "fade=t=out:st=0:d=0.45:alpha=1[bs_blur]"
        )
        filters.append(
            "[bs_sharp][bs_blur]overlay=0:0:shortest=1:enable='lt(t,0.48)'[intro_blur]"
        )
        current_label = "intro_blur"
    elif intro_style == "glitch_rgb":
        filters.append(
            f"[{current_label}]format=rgba,"
            f"rgbashift=rh=22:bh=-22:rv=-6:bv=6:enable='lt(t,0.20)',"
            f"rgbashift=rh=-16:bh=16:rv=5:bv=-5:enable='between(t,0.20,0.38)',"
            f"format=yuv420p,"
            f"eq=contrast='1+0.22*lt(t,0.38)':saturation='1+0.30*lt(t,0.38)':eval=frame[intro_gl]"
        )
        current_label = "intro_gl"
    elif intro_style == "slide_up":
        filters.append(f"[{current_label}]split=2[su_fg][su_bg_src]")
        filters.append(
            "[su_bg_src]drawbox=x=0:y=0:w=iw:h=ih:color=0x07090E:t=fill:enable='lt(t,0.42)'[su_bg]"
        )
        filters.append(
            "[su_bg][su_fg]overlay=x=0:y='if(lt(t,0.40),H*pow(1-t/0.40,3),0)':enable='lt(t,0.42)'[intro_su]"
        )
        current_label = "intro_su"
    elif intro_style == "whip_pan_left":
        filters.append(f"[{current_label}]split=2[wp_fg][wp_bg_src]")
        filters.append(
            "[wp_bg_src]drawbox=x=0:y=0:w=iw:h=ih:color=0x07090E:t=fill:enable='lt(t,0.38)'[wp_bg]"
        )
        filters.append(
            "[wp_bg][wp_fg]overlay=x='if(lt(t,0.35),W*pow(1-t/0.35,3),0)':y=0:enable='lt(t,0.38)'[intro_wp]"
        )
        current_label = "intro_wp"
    elif intro_style == "cinema_bars":
        bar_h = 460
        filters.append(f"color=c=black:s={TARGET_WIDTH}x{bar_h}:d=0.60[cb_top]")
        filters.append(f"color=c=black:s={TARGET_WIDTH}x{bar_h}:d=0.60[cb_bot]")
        filters.append(
            f"[{current_label}][cb_top]overlay=x=0:y='-({bar_h})*pow(min(1,t/0.55),1.6)':"
            f"eof_action=pass:enable='lt(t,0.55)'[cb_mid]"
        )
        filters.append(
            f"[cb_mid][cb_bot]overlay=x=0:y='{TARGET_HEIGHT - bar_h}+({bar_h})*pow(min(1,t/0.55),1.6)':"
            f"eof_action=pass:enable='lt(t,0.55)'[intro_cb]"
        )
        current_label = "intro_cb"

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

    # Optional Outro Video Transition (applied cleanly across full frame near clip end)
    outro_style = (outro_effect_style or "none").strip()
    if outro_style != "none" and clip_duration_sec is not None and clip_duration_sec >= 1.0:
        dur = float(clip_duration_sec)
        if outro_style == "fade_black":
            d_o = min(0.65, dur * 0.4)
            st_o = max(0.0, dur - d_o)
            filters.append(f"[{current_label}]fade=t=out:st={st_o:.3f}:d={d_o:.3f}[outro_fb]")
            current_label = "outro_fb"
        elif outro_style == "fade_white":
            d_o = min(0.45, dur * 0.35)
            st_o = max(0.0, dur - d_o)
            filters.append(
                f"[{current_label}]fade=t=out:st={st_o:.3f}:d={d_o:.3f}:color=white[outro_fw]"
            )
            current_label = "outro_fw"
        elif outro_style == "zoom_fade_black":
            d_o = min(0.70, dur * 0.4)
            st_o = max(0.0, dur - d_o)
            filters.append(
                f"[{current_label}]"
                f"scale=w='max({TARGET_WIDTH},ceil({TARGET_WIDTH}*(1+0.18*if(gte(t,{st_o:.3f}),pow(min(1,(t-{st_o:.3f})/{d_o:.3f}),2),0))/2)*2)':"
                f"h='max({TARGET_HEIGHT},ceil({TARGET_HEIGHT}*(1+0.18*if(gte(t,{st_o:.3f}),pow(min(1,(t-{st_o:.3f})/{d_o:.3f}),2),0))/2)*2)':eval=frame,"
                f"crop={TARGET_WIDTH}:{TARGET_HEIGHT}:(iw-{TARGET_WIDTH})/2:(ih-{TARGET_HEIGHT})/2,"
                f"fade=t=out:st={st_o:.3f}:d={d_o:.3f}[outro_zfb]"
            )
            current_label = "outro_zfb"
        elif outro_style == "blur_fade":
            d_o = min(0.75, dur * 0.45)
            st_o = max(0.0, dur - d_o)
            d_fade = min(0.45, d_o * 0.7)
            st_fade = max(0.0, dur - d_fade)
            filters.append(f"[{current_label}]split=2[ob_sharp][ob_src]")
            filters.append(
                f"[ob_src]gblur=sigma=20:enable='gte(t,{st_o:.3f})',format=rgba,"
                f"fade=t=in:st={st_o:.3f}:d={min(0.50, d_o):.3f}:alpha=1[ob_blur]"
            )
            filters.append(
                f"[ob_sharp][ob_blur]overlay=0:0:shortest=1:enable='gte(t,{st_o:.3f})',"
                f"fade=t=out:st={st_fade:.3f}:d={d_fade:.3f}[outro_bf]"
            )
            current_label = "outro_bf"
        elif outro_style == "glitch_out":
            d_o = min(0.45, dur * 0.35)
            st_o = max(0.0, dur - d_o)
            mid_o = max(st_o, dur - d_o * 0.5)
            filters.append(
                f"[{current_label}]format=rgba,"
                f"rgbashift=rh=20:bh=-20:rv=-5:bv=5:enable='between(t,{st_o:.3f},{mid_o:.3f})',"
                f"rgbashift=rh=-26:bh=26:rv=7:bv=-7:enable='gte(t,{mid_o:.3f})',"
                f"format=yuv420p,fade=t=out:st={mid_o:.3f}:d={max(0.10, dur - mid_o):.3f}[outro_gl]"
            )
            current_label = "outro_gl"
        elif outro_style == "cinema_bars_close":
            bar_h = 480
            d_o = min(0.60, dur * 0.4)
            st_o = max(0.0, dur - d_o)
            d_fade = min(0.25, d_o * 0.5)
            filters.append(f"color=c=black:s={TARGET_WIDTH}x{bar_h}:d={dur + 0.2:.2f}[cbo_top]")
            filters.append(f"color=c=black:s={TARGET_WIDTH}x{bar_h}:d={dur + 0.2:.2f}[cbo_bot]")
            filters.append(
                f"[{current_label}][cbo_top]overlay=x=0:"
                f"y='-{bar_h}*(1-pow(min(1,max(0,(t-{st_o:.3f})/{d_o:.3f})),1.5))':"
                f"shortest=1:enable='gte(t,{st_o:.3f})'[cbo_mid]"
            )
            filters.append(
                f"[cbo_mid][cbo_bot]overlay=x=0:"
                f"y='{TARGET_HEIGHT}-{bar_h}*pow(min(1,max(0,(t-{st_o:.3f})/{d_o:.3f})),1.5)':"
                f"shortest=1:enable='gte(t,{st_o:.3f})',"
                f"fade=t=out:st={max(0.0, dur - d_fade):.3f}:d={d_fade:.3f}[outro_cb]"
            )
            current_label = "outro_cb"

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
    outro_effect_style: str = "none",
    intro_sfx_path: str | Path | None = None,
    intro_audio_duration_sec: float = 3.5,
    intro_audio_volume: float = 0.82,
    outro_audio_path: str | Path | None = None,
    outro_audio_duration_sec: float = 3.0,
    outro_audio_volume: float = 0.68,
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
    outro_resolved = (
        Path(outro_audio_path).resolve()
        if outro_audio_path and Path(outro_audio_path).exists()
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

    # Track extra input indices cleanly (0=main video, optional intro, optional outro, optional bgm, stickers, overlays)
    next_input_idx = 1
    sfx_idx: int | None = None
    outro_idx: int | None = None
    bgm_idx: int | None = None
    if sfx_resolved:
        sfx_idx = next_input_idx
        next_input_idx += 1
    if outro_resolved:
        outro_idx = next_input_idx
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
        outro_effect_style=outro_effect_style,
        clip_duration_sec=trim_duration,
        reaction_peak_rel_sec=valid_reaction_sec,
        meme_stickers=sticker_inputs,
        custom_overlays=overlay_inputs,
    )

    # Build audio graph supporting: main clip audio + intro audio/music + outro music + auto-ducked BGM
    audio_map_label: str | None = None
    safe_bgm_vol = max(0.03, min(0.65, float(bgm_volume)))
    safe_intro_vol = max(0.08, min(1.20, float(intro_audio_volume)))
    safe_outro_vol = max(0.08, min(1.20, float(outro_audio_volume)))
    fade_out_st = max(0.0, trim_duration - 0.8)

    def _build_intro_audio_chain(idx: int, label: str, pad_whole: bool = False) -> str:
        assert sfx_resolved is not None
        file_dur = probe_audio_duration(sfx_resolved, default_sec=1.0)
        cap = min(trim_duration, max(0.3, float(intro_audio_duration_sec)))
        chain = f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
        if file_dur > cap + 0.12:
            fade_d = min(0.40, cap * 0.28)
            chain += (
                f"atrim=0:{cap:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=out:st={max(0.0, cap - fade_d):.3f}:d={fade_d:.3f},"
            )
        else:
            chain += f"atrim=0:{trim_duration:.3f},asetpts=PTS-STARTPTS,"
        chain += f"volume={safe_intro_vol:.3f},"
        if pad_whole:
            chain += f"apad=whole_dur={trim_duration:.3f},atrim=0:{trim_duration:.3f}[{label}]"
        else:
            chain += f"apad[{label}]"
        return chain

    def _build_outro_audio_chain(idx: int, label: str, pad_whole: bool = False) -> str:
        assert outro_resolved is not None
        file_dur = probe_audio_duration(outro_resolved, default_sec=3.0)
        actual_dur = min(
            trim_duration,
            max(0.5, float(outro_audio_duration_sec)),
            max(0.5, file_dur),
        )
        delay_ms = int(round(max(0.0, trim_duration - actual_dur) * 1000))
        fade_in_d = min(0.35, actual_dur * 0.25)
        fade_out_d = min(0.45, actual_dur * 0.30)
        fade_out_s = max(0.0, actual_dur - fade_out_d)
        chain = (
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim=0:{actual_dur:.3f},asetpts=PTS-STARTPTS,"
            f"volume={safe_outro_vol:.3f},"
            f"afade=t=in:st=0:d={fade_in_d:.3f},"
            f"afade=t=out:st={fade_out_s:.3f}:d={fade_out_d:.3f},"
            f"adelay={delay_ms}|{delay_ms},"
        )
        if pad_whole:
            chain += f"apad=whole_dur={trim_duration:.3f},atrim=0:{trim_duration:.3f}[{label}]"
        else:
            chain += f"apad[{label}]"
        return chain

    has_extra_audio = (sfx_idx is not None) or (outro_idx is not None) or (bgm_idx is not None)

    if info.has_audio and has_extra_audio:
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
            audio_parts.append(_build_intro_audio_chain(sfx_idx, "sfx_a", pad_whole=False))
            mix_inputs.append("[sfx_a]")

        if outro_idx is not None:
            audio_parts.append(_build_outro_audio_chain(outro_idx, "outro_a", pad_whole=False))
            mix_inputs.append("[outro_a]")

        audio_parts.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:"
            "dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]"
        )
        filter_complex += ";" + ";".join(audio_parts)
        audio_map_label = "[aout]"
    elif (not info.has_audio) and has_extra_audio:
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
                _build_intro_audio_chain(sfx_idx, "sfx_only", pad_whole=(len(mix_inputs) == 0))
            )
            mix_inputs.append("[sfx_only]")
        if outro_idx is not None:
            audio_parts.append(
                _build_outro_audio_chain(outro_idx, "outro_only", pad_whole=(len(mix_inputs) == 0))
            )
            mix_inputs.append("[outro_only]")
        if len(mix_inputs) == 1:
            audio_parts.append(f"{mix_inputs[0]}alimiter=limit=0.95[aout]")
        else:
            audio_parts.append(
                f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:"
                f"dropout_transition=0:normalize=0,atrim=0:{trim_duration:.3f},alimiter=limit=0.95[aout]"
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
        if outro_resolved:
            cmd.extend(["-i", str(outro_resolved)])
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
