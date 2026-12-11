"""AI Viral Thumbnail & 9:16 Reels/Shorts Cover Generator powered by Gemini Nano Banana."""

from __future__ import annotations

import base64
import logging
import subprocess
from pathlib import Path
from typing import Any

from ..config import NO_WINDOW_FLAGS
from ..models import LayoutPreset
from .hype_audio import detect_audio_hype_peaks
from .renderer import _rect_to_pixels, probe_media

logger = logging.getLogger(__name__)

STYLE_PRESETS: dict[str, dict[str, str]] = {
    "esports_crimson": {
        "label": "Esports Neon Crimson",
        "description": "High-CTR neon crimson & cyan rim glow with bold 3D white/yellow Valorant typography.",
        "prompt": (
            "High-CTR esports Valorant thumbnail style. Dramatic neon crimson (#FF4655) and electric cyan rim lighting "
            "around the streamer's face, intense contrast, subtle motion blur on the gameplay background, bold thick "
            "3D white-and-yellow uppercase impact text with heavy dark drop shadow."
        ),
    },
    "shock_reaction": {
        "label": "Shock Reaction Cutout",
        "description": "Huge hyped facecam reaction with crisp white outline & explosive red spotlight.",
        "prompt": (
            "Viral gaming Shorts/Reels cover style. Enlarge the streamer's real shocked/hyped reaction face prominently "
            "with a crisp glowing white creator-cutout outline, dramatic red spotlight behind them, dynamic Valorant "
            "gunfight backdrop, explosive bold uppercase impact lettering."
        ),
    },
    "tactical_clean": {
        "label": "Radiant Tactical Clean",
        "description": "Deep obsidian contrast, teal & gold glow, razor-sharp crosshair focal point.",
        "prompt": (
            "Clean Radiant-rank Valorant aesthetic. Deep obsidian dark vignette, razor-sharp gunfight focal point, "
            "subtle teal and gold accent glow around the streamer, ultra-clean geometric bold gaming typography."
        ),
    },
    "neon_hype": {
        "label": "Indian Esports Neon Hype",
        "description": "Electric purple & yellow energy streaks, boosted weapon skin glow, viral Hindi/Hinglish energy.",
        "prompt": (
            "Vibrant high-energy esports montage cover. Electric violet and neon yellow energy streaks behind the "
            "streamer's face, boosted Valorant weapon skin glow, bold yellow highlight text with thick black outline."
        ),
    },
}


def _save_as_jpeg(raw_bytes: bytes, output_path: Path) -> Path:
    """Save image bytes as a guaranteed valid JPEG (converts via FFmpeg if model returned PNG/WebP)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if raw_bytes[:2] == b"\xff\xd8":
        output_path.write_bytes(raw_bytes)
        return output_path

    tmp_in = output_path.with_suffix(".raw_img")
    tmp_in.write_bytes(raw_bytes)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(tmp_in),
                "-q:v",
                "2",
                str(output_path),
            ],
            check=True,
            capture_output=True,
            creationflags=NO_WINDOW_FLAGS,
        )
    finally:
        tmp_in.unlink(missing_ok=True)
    return output_path


def crop_facecam_from_image(
    source_image: Path,
    preset: LayoutPreset,
    output_facecam_path: Path,
) -> Path | None:
    """Crop the streamer's Facecam region out of a 16:9 image using the saved LayoutPreset."""
    if not source_image.exists():
        return None
    try:
        info = probe_media(source_image)
        fc_w, fc_h, fc_x, fc_y = _rect_to_pixels(preset.facecam_rect, info.width, info.height)
        output_facecam_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(source_image),
                "-vf",
                f"crop={fc_w}:{fc_h}:{fc_x}:{fc_y},scale=768:-2",
                "-q:v",
                "2",
                str(output_facecam_path),
            ],
            check=True,
            capture_output=True,
            creationflags=NO_WINDOW_FLAGS,
        )
        return output_facecam_path if output_facecam_path.exists() else None
    except Exception as exc:
        logger.warning("Facecam crop skipped: %s", exc)
        return None


def crop_gameplay_from_image(
    source_image: Path,
    preset: LayoutPreset,
    output_gameplay_path: Path,
) -> Path:
    """
    Crop strictly to the clean Valorant gameplay focus region (excluding the streamer facecam corner)
    for 9:16 gameplay-only covers.
    """
    if not source_image.exists():
        return source_image
    try:
        info = probe_media(source_image)
        gp_w, gp_h, gp_x, gp_y = _rect_to_pixels(preset.gameplay_rect, info.width, info.height)
        output_gameplay_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(source_image),
                "-vf",
                f"crop={gp_w}:{gp_h}:{gp_x}:{gp_y}",
                "-q:v",
                "2",
                str(output_gameplay_path),
            ],
            check=True,
            capture_output=True,
            creationflags=NO_WINDOW_FLAGS,
        )
        return output_gameplay_path if output_gameplay_path.exists() else source_image
    except Exception as exc:
        logger.warning("Gameplay crop skipped: %s", exc)
        return source_image


def resolve_significant_moment_sec(
    raw_video_path: str | Path,
    *,
    start_sec: float,
    end_sec: float,
    explicit_frame_sec: float | None = None,
    peak_moment_sec: float | None = None,
) -> float:
    """
    Locate the exact timestamp of a significant clip moment (kill, clutch, or whiff) for the 9:16 cover:
      1. User-specified explicit_frame_sec
      2. Gemini-identified peak_moment_sec
      3. Local audio hype/gunfire/reaction peak inside [start_sec, end_sec]
      4. Fallback 55% into trimmed clip
    """
    if explicit_frame_sec is not None and explicit_frame_sec >= 0.0:
        return round(float(explicit_frame_sec), 2)
    if peak_moment_sec is not None and start_sec <= peak_moment_sec <= max(end_sec, start_sec + 0.5):
        return round(float(peak_moment_sec), 2)

    clip_len = max(1.0, end_sec - start_sec)
    try:
        peaks = detect_audio_hype_peaks(
            raw_video_path,
            max_peaks=8,
            window_sec=min(10.0, clip_len),
            min_separation_sec=max(2.0, clip_len * 0.15),
        )
        in_window = [p for p in peaks if start_sec <= p.peak_sec <= end_sec]
        if in_window:
            # Slightly back off 0.35s from loud vocal scream peak to catch the kill/whiff visually!
            return round(max(start_sec + 0.2, in_window[0].peak_sec - 0.35), 2)
    except Exception as exc:
        logger.debug("Peak moment audio detection skipped: %s", exc)

    return round(start_sec + clip_len * 0.55, 2)


def extract_clip_reference_frames(
    raw_video_path: str | Path,
    preset: LayoutPreset,
    *,
    at_sec: float,
    out_dir: Path,
    prefix: str = "ref",
    crop_gameplay_only: bool = False,
) -> tuple[Path, Path | None]:
    """
    Extract both the peak gameplay frame AND a crisp zoomed Facecam crop JPEG.
    When crop_gameplay_only=True (default for 9:16 covers), crops strictly to preset.gameplay_rect
    so the streamer's webcam overlay is completely excluded.
    """
    raw_path = Path(raw_video_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    full_path = out_dir / f"{prefix}_full.jpg"
    gameplay_path = out_dir / f"{prefix}_gameplay.jpg"
    facecam_path = out_dir / f"{prefix}_facecam.jpg"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, at_sec):.2f}",
            "-i",
            str(raw_path),
            "-frames:v",
            "1",
            "-vf",
            "scale=1920:-2",
            "-q:v",
            "2",
            str(full_path),
        ],
        check=True,
        capture_output=True,
        creationflags=NO_WINDOW_FLAGS,
    )

    if crop_gameplay_only:
        gp_out = crop_gameplay_from_image(full_path, preset, gameplay_path)
        return gp_out, None

    cropped_cam = crop_facecam_from_image(full_path, preset, facecam_path)
    return full_path, cropped_cam


def build_thumbnail_prompt(
    *,
    hook_text: str,
    aspect_ratio: str,
    style_preset: str,
    language_style: str = "hinglish_gaming",
    extra_instructions: str = "",
) -> str:
    style_desc = STYLE_PRESETS.get(style_preset, STYLE_PRESETS["esports_crimson"])["prompt"]
    safe_zone_rule = (
        "CRITICAL FOR 9:16 REELS/SHORTS COVER: Keep the streamer's face and the bold text strictly inside the "
        "CENTER 1:1 square safe zone so nothing gets cut off on Instagram's profile grid or hidden behind Shorts/Reels UI buttons."
        if aspect_ratio == "9:16"
        else "CRITICAL FOR 16:9 YOUTUBE THUMBNAIL: Place the streamer's expressive real face prominently on one side, "
        "crisp Valorant gunfight action on the opposite side, and huge ultra-legible 2-4 word text with high contrast."
    )
    vibe_rule = (
        "Target an energetic Indian Valorant YouTube/Instagram gaming audience (bold Hinglish gaming creator aesthetic)."
        if language_style == "hinglish_gaming"
        else "Target a global competitive Valorant esports audience."
    )
    clean_hook = hook_text.strip().upper()[:48]
    prompt = (
        "Create a viral Valorant gaming thumbnail/cover using the attached real gameplay frame and real streamer facecam image. "
        "IMPORTANT: Preserve the streamer's EXACT real face, skin tone, hair, headphones, and live reaction expression from the facecam image — "
        "do NOT replace them with a generic fictional gamer. "
        f"Style: {style_desc} "
        f"Render ONLY this exact bold text cleanly with zero typos: \"{clean_hook}\". "
        "Do not add extra random text, watermarks, or gibberish letters. "
        f"{safe_zone_rule} {vibe_rule}"
    )
    if extra_instructions.strip():
        prompt = f"{prompt} Additional instructions: {extra_instructions.strip()}"
    return prompt


def generate_ai_thumbnail(
    *,
    gameplay_frame_path: Path,
    facecam_frame_path: Path | None,
    output_path: Path,
    hook_text: str,
    aspect_ratio: str = "9:16",
    style_preset: str = "esports_crimson",
    language_style: str = "hinglish_gaming",
    api_key: str,
    model: str = "gemini-nano-banana-2.1",
    extra_instructions: str = "",
) -> tuple[Path, str, str]:
    """
    Generate a 2K viral thumbnail/cover via Gemini Nano Banana Interactions API.
    Returns (saved_jpeg_path, interaction_id, prompt_used).
    """
    from google import genai  # type: ignore

    if not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured. Add it in Settings -> Gemini AI & Captions.")

    prompt = build_thumbnail_prompt(
        hook_text=hook_text,
        aspect_ratio=aspect_ratio,
        style_preset=style_preset,
        language_style=language_style,
        extra_instructions=extra_instructions,
    )

    inputs: list[dict[str, Any]] = [
        {"type": "text", "text": prompt},
        {
            "type": "image",
            "mime_type": "image/jpeg",
            "data": base64.b64encode(gameplay_frame_path.read_bytes()).decode("utf-8"),
        },
    ]
    if facecam_frame_path and facecam_frame_path.exists():
        inputs.append(
            {
                "type": "image",
                "mime_type": "image/jpeg",
                "data": base64.b64encode(facecam_frame_path.read_bytes()).decode("utf-8"),
            }
        )

    client = genai.Client(
        api_key=api_key,
        http_options={
            "timeout": 90_000,
            "retry_options": {"attempts": 1},
        },
    )

    image_size = "1K" if model == "gemini-3.1-flash-lite-image" else "2K"
    interaction = client.interactions.create(
        model=model,
        input=inputs,
        response_format={
            "type": "image",
            "mime_type": "image/jpeg",
            "aspect_ratio": aspect_ratio,
            "image_size": image_size,
        },
    )

    out_img = getattr(interaction, "output_image", None)
    if not out_img or not getattr(out_img, "data", None):
        raise RuntimeError(f"Gemini model '{model}' did not return an image. Check API key tier or prompt.")

    raw_bytes = base64.b64decode(out_img.data)
    saved = _save_as_jpeg(raw_bytes, output_path)
    return saved, str(interaction.id), prompt


def refine_ai_thumbnail(
    *,
    previous_interaction_id: str,
    instruction: str,
    output_path: Path,
    aspect_ratio: str,
    api_key: str,
    model: str = "gemini-nano-banana-2.1",
) -> tuple[Path, str]:
    """Conversational multi-turn thumbnail tweak using previous_interaction_id."""
    from google import genai  # type: ignore

    if not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    client = genai.Client(
        api_key=api_key,
        http_options={
            "timeout": 90_000,
            "retry_options": {"attempts": 1},
        },
    )

    image_size = "1K" if model == "gemini-3.1-flash-lite-image" else "2K"
    interaction = client.interactions.create(
        model=model,
        previous_interaction_id=previous_interaction_id,
        input=(
            f"Refine the previous Valorant thumbnail while keeping the streamer's exact real face intact: "
            f"{instruction.strip()}"
        ),
        response_format={
            "type": "image",
            "mime_type": "image/jpeg",
            "aspect_ratio": aspect_ratio,
            "image_size": image_size,
        },
    )

    out_img = getattr(interaction, "output_image", None)
    if not out_img or not getattr(out_img, "data", None):
        raise RuntimeError("Gemini refinement did not return an image.")

    raw_bytes = base64.b64decode(out_img.data)
    saved = _save_as_jpeg(raw_bytes, output_path)
    return saved, str(interaction.id)


def generate_fallback_stylized_cover(
    *,
    gameplay_frame_path: Path,
    facecam_frame_path: Path | None,
    output_path: Path,
    hook_text: str,
    aspect_ratio: str = "9:16",
    style_preset: str = "esports_crimson",
) -> Path:
    """
    Fast local zero-API FFmpeg stylized esports thumbnail/cover composer.
    Supports all 4 color-graded style presets and outputs 1080x1920 (9:16) or 1920x1080 (16:9) JPEG.
    """
    output_path = Path(output_path).resolve()
    gameplay_frame_path = Path(gameplay_frame_path).resolve()
    facecam_resolved = (
        Path(facecam_frame_path).resolve()
        if facecam_frame_path and Path(facecam_frame_path).exists()
        else None
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = (1080, 1920) if aspect_ratio == "9:16" else (1920, 1080)
    safe_text = (
        hook_text.strip()
        .upper()[:32]
        .replace("\\", "")
        .replace("'", "")
        .replace(":", " ")
        .replace("%", "PCT")
    )

    palette_map = {
        "esports_crimson": ("0xFF4655", "0xFFE600", "contrast=1.22:saturation=1.28:brightness=-0.08"),
        "shock_reaction": ("0xFFFFFF", "0xFF4655", "contrast=1.25:saturation=1.35:brightness=-0.06"),
        "tactical_clean": ("0x00E5FF", "0xFFFFFF", "contrast=1.18:saturation=1.15:brightness=-0.10"),
        "neon_hype": ("0xA855F7", "0xFFE600", "contrast=1.24:saturation=1.42:brightness=-0.07"),
    }
    accent, text_color, grade = palette_map.get(style_preset, palette_map["esports_crimson"])

    fonts_dir = Path(r"C:\Windows\Fonts")
    font_opt = ""
    cwd: str | None = None
    for candidate in ("impact.ttf", "arialbd.ttf", "arial.ttf", "segoeui.ttf"):
        if (fonts_dir / candidate).exists():
            font_opt = f"fontfile='{candidate}':"
            cwd = str(fonts_dir)
            break

    inputs = ["-i", str(gameplay_frame_path)]
    if facecam_resolved:
        inputs.extend(["-i", str(facecam_resolved)])
        if aspect_ratio == "9:16":
            # Keep Facecam + Hook Banner strictly inside the centered 1080x1080 Instagram 1:1 grid safe zone (y=420..1500)
            fc = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                f"eq={grade},vignette=PI/4[bg];"
                f"[1:v]scale=780:500:force_original_aspect_ratio=increase,crop=780:500,"
                f"eq=contrast=1.12:saturation=1.15,"
                f"pad=iw+18:ih+18:9:9:color={accent}@0.98[cam];"
                f"[bg][cam]overlay=(W-w)/2:465,"
                f"drawbox=x=54:y=1020:w=972:h=185:color=0x07090E@0.90:t=fill,"
                f"drawbox=x=54:y=1020:w=972:h=10:color={accent}@1.0:t=fill,"
                f"drawbox=x=54:y=1197:w=972:h=8:color={accent}@0.85:t=fill,"
                f"drawtext={font_opt}text='{safe_text}':fontcolor={text_color}:fontsize=86:"
                f"borderw=6:bordercolor=black:shadowcolor=black@0.85:shadowx=4:shadowy=4:"
                f"x=(w-text_w)/2:y=1070[out]"
            )
        else:
            fc = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                f"eq={grade},vignette=PI/4[bg];"
                f"[1:v]scale=720:580:force_original_aspect_ratio=increase,crop=720:580,"
                f"eq=contrast=1.12:saturation=1.15,"
                f"pad=iw+20:ih+20:10:10:color={accent}@0.98[cam];"
                f"[bg][cam]overlay=70:(H-h)/2,"
                f"drawbox=x=840:y=385:w=1010:h=250:color=0x07090E@0.88:t=fill,"
                f"drawbox=x=840:y=385:w=1010:h=12:color={accent}@1.0:t=fill,"
                f"drawbox=x=840:y=625:w=1010:h=10:color={accent}@0.85:t=fill,"
                f"drawtext={font_opt}text='{safe_text}':fontcolor={text_color}:fontsize=104:"
                f"borderw=7:bordercolor=black:shadowcolor=black@0.85:shadowx=5:shadowy=5:"
                f"x=840+(1010-text_w)/2:y=462[out]"
            )
    else:
        fc = (
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"eq={grade},vignette=PI/4,"
            f"drawbox=x=80:y={h // 2 - 105}:w={w - 160}:h=210:color=0x07090E@0.88:t=fill,"
            f"drawbox=x=80:y={h // 2 - 105}:w={w - 160}:h=10:color={accent}@1.0:t=fill,"
            f"drawtext={font_opt}text='{safe_text}':fontcolor={text_color}:fontsize=94:"
            f"borderw=7:bordercolor=black:x=(w-text_w)/2:y={h // 2 - 42}[out]"
        )

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *inputs,
        "-filter_complex",
        fc,
        "-map",
        "[out]",
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(output_path),
    ]
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, creationflags=NO_WINDOW_FLAGS)
    return output_path


def save_uploaded_9x16_cover(
    raw_bytes: bytes,
    output_path: Path,
    *,
    fit_mode: str = "cover",
    target_w: int = 1080,
    target_h: int = 1920,
) -> Path:
    """
    Validate and normalize a user-uploaded image (PNG/JPG/WebP) into a crisp 1080x1920 JPEG 9:16 cover.
    fit_mode:
      - 'cover': aspect-preserving center crop filling 1080x1920 edge-to-edge (recommended for vertical art)
      - 'contain_blur': preserves the entire image centered over a blurred backdrop (ideal for 16:9 / 1:1 art)
    """
    from io import BytesIO
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    if not raw_bytes:
        raise ValueError("Uploaded cover image is empty.")
    if len(raw_bytes) > 20 * 1024 * 1024:
        raise ValueError("Cover image exceeds 20 MB limit.")

    try:
        img = Image.open(BytesIO(raw_bytes))
        img = ImageOps.exif_transpose(img)
    except Exception as exc:
        raise ValueError(f"Invalid image file: {exc}") from exc

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (11, 14, 20))
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")

    if fit_mode == "contain_blur":
        backdrop = ImageOps.fit(
            img, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)
        )
        backdrop = backdrop.filter(ImageFilter.GaussianBlur(radius=28))
        backdrop = ImageEnhance.Brightness(backdrop).enhance(0.55)
        fg = img.copy()
        fg.thumbnail((target_w, target_h), Image.Resampling.LANCZOS)
        x = (target_w - fg.width) // 2
        y = (target_h - fg.height) // 2
        backdrop.paste(fg, (x, y))
        canvas = backdrop
    else:
        canvas = ImageOps.fit(
            img, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)
        )

    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="JPEG", quality=94, optimize=True)
    return output_path
