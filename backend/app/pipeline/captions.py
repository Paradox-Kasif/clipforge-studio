"""Word-level speech transcription (FFmpeg->NumPy + faster-whisper) and stylized ASS subtitle generation."""

from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ..models import CaptionSegment, CaptionStyle, CaptionWord

logger = logging.getLogger(__name__)

_WHISPER_LOCK = threading.Lock()
_WHISPER_CACHE: dict[tuple[str, str], Any] = {}
_CUDA_UNAVAILABLE = False

HINGLISH_VALORANT_PROMPT = (
    "Valorant stream voice comms in Hinglish and English. "
    "bhai, arey, kya shot tha, op, clutch, ace, 4K, 3K, Vandal, Phantom, Operator, "
    "Reyna, Jett, Omen, Clove, Iso, Ascent, Bind, Haven, Lotus, spike, defuse, "
    "headshot, one tap, bro, lets go, no way, insane, peek, flash, smoke."
)

GLOBAL_VALORANT_PROMPT = (
    "Valorant esports voice comms: clutch, ace, 4K, 3K, Vandal, Phantom, Operator, "
    "Reyna, Jett, Omen, Clove, Ascent, Bind, Haven, spike, defuse, headshot, one tap, flick."
)


def hex_to_ass_color(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB hex string to ASS &HAABBGGRR format."""
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        cleaned = "FFFFFF"
    r = cleaned[0:2]
    g = cleaned[2:4]
    b = cleaned[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def format_ass_time(seconds: float) -> str:
    """Format seconds as H:MM:SS.cc for ASS subtitles."""
    sec = max(0.0, seconds)
    hours = int(sec // 3600)
    minutes = int((sec % 3600) // 60)
    secs = int(sec % 60)
    centis = int(round((sec - int(sec)) * 100))
    if centis >= 100:
        centis = 99
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def get_whisper_initial_prompt(language_style: str = "hinglish_gaming") -> str:
    return (
        HINGLISH_VALORANT_PROMPT
        if language_style == "hinglish_gaming"
        else GLOBAL_VALORANT_PROMPT
    )


def decode_audio_window_ffmpeg(
    media_path: str | Path,
    *,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    sample_rate: int = 16000,
) -> np.ndarray:
    """
    Decode audio directly to 16kHz mono float32 NumPy array via FFmpeg.
    Completely bypasses PyAV (av>=19 removed metadata_errors kwarg used by faster-whisper)
    and slices strictly to [start_sec, end_sec] for 5x faster processing on 120s OBS replays.
    """
    cmd: list[str] = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
    ]
    if start_sec > 0.0:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    if end_sec is not None and end_sec > start_sec:
        cmd.extend(["-t", f"{(end_sec - start_sec):.3f}"])
    cmd.extend(
        [
            "-i",
            str(media_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "f32le",
            "pipe:1",
        ]
    )
    creationflags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    res = subprocess.run(
        cmd,
        capture_output=True,
        check=True,
        creationflags=creationflags,
    )
    if not res.stdout:
        return np.zeros(0, dtype=np.float32)
    usable = (len(res.stdout) // 4) * 4
    return np.frombuffer(res.stdout[:usable], dtype=np.float32).copy()


def _get_whisper_model(model_size: str, device: str, compute_type: str):
    from faster_whisper import WhisperModel  # type: ignore

    key = (model_size, device)
    with _WHISPER_LOCK:
        if key not in _WHISPER_CACHE:
            _WHISPER_CACHE[key] = WhisperModel(model_size, device=device, compute_type=compute_type)
        return _WHISPER_CACHE[key]


def transcribe_with_faster_whisper(
    media_path: str | Path,
    *,
    model_size: str = "small",
    language_style: str = "hinglish_gaming",
    start_sec: float = 0.0,
    end_sec: float | None = None,
) -> list[CaptionSegment]:
    """
    Run local word-level transcription with faster-whisper using FFmpeg->NumPy audio decoding.
    Automatically tries CUDA first and safely falls back to CPU int8 if CUDA DLLs (e.g. cublas64_12)
    are missing during either model initialization or inference.
    Timestamps are returned in source-media coordinates (offset by +start_sec).
    """
    global _CUDA_UNAVAILABLE

    audio = decode_audio_window_ffmpeg(
        media_path,
        start_sec=start_sec,
        end_sec=end_sec,
        sample_rate=16000,
    )
    if audio.size < 1600:  # < 0.1s
        return []

    attempts = (
        [("cpu", "int8")]
        if _CUDA_UNAVAILABLE
        else [("cuda", "float16"), ("cpu", "int8")]
    )
    raw_segments = None
    last_exc: Exception | None = None

    for device, compute_type in attempts:
        try:
            model = _get_whisper_model(model_size, device, compute_type)
            segments_iter, _info = model.transcribe(
                audio,
                word_timestamps=True,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 350},
                language="en",
                initial_prompt=get_whisper_initial_prompt(language_style),
            )
            # Consume generator inside try block so runtime CUDA DLL errors trigger CPU fallback
            raw_segments = list(segments_iter)
            break
        except Exception as exc:
            last_exc = exc
            if device == "cuda":
                _CUDA_UNAVAILABLE = True
                logger.info(
                    "CUDA faster-whisper unavailable (%s); falling back to CPU int8", exc
                )
            else:
                raise

    if raw_segments is None:
        if last_exc:
            raise last_exc
        return []

    offset = max(0.0, float(start_sec))
    results: list[CaptionSegment] = []
    for seg in raw_segments:
        words: list[CaptionWord] = []
        if seg.words:
            for w in seg.words:
                word_txt = (w.word or "").strip()
                if word_txt:
                    words.append(
                        CaptionWord(
                            word=word_txt,
                            start=round(float(w.start) + offset, 3),
                            end=round(float(w.end) + offset, 3),
                        )
                    )
        text = (seg.text or "").strip()
        if text:
            results.append(
                CaptionSegment(
                    start=round(float(seg.start) + offset, 3),
                    end=round(float(seg.end) + offset, 3),
                    text=text,
                    words=words,
                )
            )
    return results


def expand_segments_to_words(segments: list[CaptionSegment]) -> list[CaptionWord]:
    """Ensure every segment has word-level timing (interpolating evenly if missing)."""
    all_words: list[CaptionWord] = []
    for seg in segments:
        if seg.words:
            all_words.extend(seg.words)
            continue
        raw_words = [w for w in seg.text.strip().split() if w]
        if not raw_words:
            continue
        dur = max(0.15, seg.end - seg.start)
        step = dur / len(raw_words)
        for idx, token in enumerate(raw_words):
            w_start = seg.start + idx * step
            w_end = seg.start + (idx + 1) * step
            all_words.append(CaptionWord(word=token, start=w_start, end=w_end))
    return all_words


def generate_ass_subtitles(
    segments: list[CaptionSegment],
    output_ass_path: str | Path,
    *,
    style: CaptionStyle | None = None,
    trim_offset_sec: float = 0.0,
    clip_duration_sec: float | None = None,
    hook_banner_text: str | None = None,
    hook_banner_duration_sec: float = 2.5,
) -> Path:
    """
    Generate an animated active-word highlight .ass file targeting 1080x1920 vertical canvas,
    plus an optional pop-in 0-2.5s Viral Hook Banner at the top.
    Adjusts timestamps relative to trim_offset_sec.
    """
    style = style or CaptionStyle()
    output_ass_path = Path(output_ass_path)
    output_ass_path.parent.mkdir(parents=True, exist_ok=True)

    primary_ass = hex_to_ass_color(style.primary_color)
    highlight_ass = hex_to_ass_color(style.highlight_color)
    outline_ass = hex_to_ass_color(style.outline_color)
    shadow_ass = hex_to_ass_color("#000000", alpha=110)
    banner_bg_ass = hex_to_ass_color("#FF4655", alpha=24)  # Vivid Valorant Crimson pill box
    banner_txt_ass = hex_to_ass_color("#FFFFFF", alpha=0)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style.font_name},{style.font_size},{primary_ass},{highlight_ass},{outline_ass},{shadow_ass},-1,0,0,0,100,100,0,0,1,{style.outline_width},3,2,72,72,{style.margin_bottom},1
Style: HookBanner,{style.font_name},56,{banner_txt_ass},{banner_txt_ass},{banner_bg_ass},{shadow_ass},-1,0,0,0,100,100,1,0,3,18,0,8,70,70,135,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines: list[str] = [header]

    # Optional 0-2.5s Viral Hook Banner with snappy pop-in bounce + smooth fade out
    clean_hook = (hook_banner_text or "").strip()
    if clean_hook and hook_banner_duration_sec > 0.3:
        banner_end = hook_banner_duration_sec
        if clip_duration_sec is not None:
            banner_end = min(banner_end, max(0.8, clip_duration_sec - 0.1))
        display_hook = escape_ass_text(clean_hook.upper()[:52])
        anim_tags = r"{\fscx65\fscy65\t(0,140,\fscx108\fscy108)\t(140,240,\fscx100\fscy100)\fad(70,260)}"
        lines.append(
            f"Dialogue: 2,{format_ass_time(0.05)},{format_ass_time(banner_end)},HookBanner,,0,0,0,,{anim_tags}  {display_hook}  \n"
        )

    words = expand_segments_to_words(segments)
    shifted_words: list[CaptionWord] = []
    for w in words:
        s = w.start - trim_offset_sec
        e = w.end - trim_offset_sec
        if e <= 0.0:
            continue
        if clip_duration_sec is not None and s >= clip_duration_sec:
            continue
        s = max(0.0, s)
        if clip_duration_sec is not None:
            e = min(clip_duration_sec, e)
        if e - s < 0.04:
            e = s + 0.08
        shifted_words.append(CaptionWord(word=w.word, start=s, end=e))

    chunk_size = max(1, style.words_per_line)

    for i in range(0, len(shifted_words), chunk_size):
        chunk = shifted_words[i : i + chunk_size]
        if not chunk:
            continue
        for active_idx, active_word in enumerate(chunk):
            ev_start = active_word.start
            if active_idx + 1 < len(chunk):
                ev_end = max(active_word.end, chunk[active_idx + 1].start)
            else:
                ev_end = active_word.end
            if ev_end <= ev_start:
                ev_end = ev_start + 0.12

            styled_tokens: list[str] = []
            for j, token in enumerate(chunk):
                txt = token.word.upper() if style.uppercase else token.word
                txt = escape_ass_text(txt)
                if j == active_idx:
                    styled_tokens.append(
                        f"{{\\c{highlight_ass}\\fscx112\\fscy112}}{txt}{{\\r}}"
                    )
                else:
                    styled_tokens.append(txt)

            dialogue_text = " ".join(styled_tokens)
            lines.append(
                f"Dialogue: 0,{format_ass_time(ev_start)},{format_ass_time(ev_end)},Default,,0,0,0,,{dialogue_text}\n"
            )

    output_ass_path.write_text("".join(lines), encoding="utf-8")
    return output_ass_path
