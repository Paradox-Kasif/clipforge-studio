"""Pro Photoshop-style Esports Thumbnail Compositor (rembg AI Facecam Cutout + Pillow 3D Typography + Cloudflare FLUX + Gemini Art Director)."""

from __future__ import annotations

import base64
import io
import json
import logging
import math
import threading
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

logger = logging.getLogger(__name__)

_REMBG_LOCK = threading.Lock()
_REMBG_SESSIONS: dict[str, Any] = {}


PALETTES: dict[str, dict[str, Any]] = {
    "esports_crimson": {
        "accent": (255, 70, 85),         # Valorant Crimson #FF4655
        "secondary": (0, 229, 255),      # Electric Cyan #00E5FF
        "line1_top": (255, 255, 255),
        "line1_bot": (210, 222, 240),
        "line2_top": (255, 244, 92),     # Electric Yellow
        "line2_bot": (255, 138, 0),      # Blaze Orange
        "outline": (255, 255, 255),
        "tint": (28, 8, 16),
        "badge_default": "VALORANT LIVE",
        "flux_theme": "explosive crimson red and electric cyan neon Valorant esports arena, glowing embers, dramatic smoke, intense tactical lighting, ultra-detailed 8k background, no text, no people",
    },
    "shock_reaction": {
        "accent": (255, 45, 85),         # Hot Red
        "secondary": (255, 224, 51),     # Shock Yellow
        "line1_top": (255, 240, 70),
        "line1_bot": (255, 165, 0),
        "line2_top": (255, 255, 255),
        "line2_bot": (255, 195, 205),
        "outline": (255, 255, 255),
        "tint": (36, 6, 12),
        "badge_default": "NO WAY!!",
        "flux_theme": "dramatic blazing red spotlight explosion in a dark gaming arena, floating glowing sparks and smoke shockwaves, dramatic high-contrast esports background, no text, no people",
    },
    "tactical_clean": {
        "accent": (0, 229, 255),         # Jett / Radiant Cyan
        "secondary": (245, 196, 66),     # Radiant Gold
        "line1_top": (255, 255, 255),
        "line1_bot": (185, 238, 255),
        "line2_top": (120, 248, 255),
        "line2_bot": (0, 172, 230),
        "outline": (235, 252, 255),
        "tint": (6, 20, 32),
        "badge_default": "RADIANT PLAYS",
        "flux_theme": "sleek futuristic dark teal and radiant gold Valorant tactical cyber corridor, subtle volumetric cyan light shafts and dust motes, crisp high-contrast esports backdrop, no text, no people",
    },
    "neon_hype": {
        "accent": (176, 68, 255),        # Reyna Neon Purple
        "secondary": (255, 232, 46),     # Electric Yellow
        "line1_top": (255, 255, 255),
        "line1_bot": (232, 205, 255),
        "line2_top": (255, 246, 82),
        "line2_bot": (255, 152, 0),
        "outline": (255, 245, 150),
        "tint": (24, 8, 38),
        "badge_default": "OP CLUTCH",
        "flux_theme": "vibrant purple and electric yellow cyberpunk Valorant energy storm, neon plasma streaks, dark glowing futuristic battlefield, ultra-vibrant esports background, no text, no people",
    },
}


def _load_display_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fonts_dir = Path(r"C:\Windows\Fonts")
    for name in ("impact.ttf", "ariblk.ttf", "arialbd.ttf", "segoeuib.ttf"):
        candidate = fonts_dir / name
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _get_rembg_session(model_name: str = "u2net_human_seg"):
    with _REMBG_LOCK:
        if model_name not in _REMBG_SESSIONS:
            from rembg import new_session  # type: ignore

            _REMBG_SESSIONS[model_name] = new_session(model_name)
        return _REMBG_SESSIONS[model_name]


def cutout_facecam_subject(facecam_path: Path, *, use_ai_rembg: bool = True) -> tuple[Image.Image, bool]:
    """
    Isolate the streamer's real face, headphones, and shoulders from the webcam image using rembg.
    Returns (RGBA cutout image trimmed to subject bbox, is_true_cutout).
    Falls back cleanly if the image is synthetic/empty or rembg cannot isolate a subject.
    """
    raw = Image.open(facecam_path).convert("RGBA")
    if not use_ai_rembg:
        return _stylized_portrait_card(raw), False

    for model_name in ("u2net_human_seg", "u2net"):
        try:
            from rembg import remove  # type: ignore

            session = _get_rembg_session(model_name)
            cut = remove(raw, session=session, post_process_mask=True)
            if not isinstance(cut, Image.Image):
                cut = Image.open(io.BytesIO(cut)).convert("RGBA")
            else:
                cut = cut.convert("RGBA")

            alpha = np.array(cut.split()[3], dtype=np.uint8)
            coverage = float(np.mean(alpha > 40))
            if 0.06 <= coverage <= 0.96:
                bbox = cut.split()[3].point(lambda p: 255 if p > 30 else 0).getbbox()
                if bbox:
                    cut = cut.crop(bbox)
                return cut, True
        except Exception as exc:
            logger.warning("rembg (%s) cutout skipped: %s", model_name, exc)

    return _stylized_portrait_card(raw), False


def _stylized_portrait_card(img: Image.Image) -> Image.Image:
    """Clean rounded-corner portrait fallback when no human subject exists (e.g. synthetic demo frames)."""
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    radius = max(18, min(w, h) // 10)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=radius, fill=255)
    out = img.copy()
    out.putalpha(mask)
    return out


def _cover_resize(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / max(src_w, 1), target_h / max(src_h, 1))
    nw = max(target_w, int(round(src_w * scale)))
    nh = max(target_h, int(round(src_h * scale)))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - target_w) // 2
    top = (nh - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def _make_radial_glow(
    width: int,
    height: int,
    center: tuple[float, float],
    radius: float,
    color: tuple[int, int, int],
    peak_alpha: float = 0.72,
) -> Image.Image:
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dist = np.sqrt((xx - center[0]) ** 2 + (yy - center[1]) ** 2)
    falloff = np.clip(1.0 - (dist / max(radius, 1.0)), 0.0, 1.0) ** 2.2
    alpha = np.clip(falloff * peak_alpha * 255.0, 0, 255).astype(np.uint8)
    arr = np.zeros((height, width, 4), dtype=np.uint8)
    arr[..., 0] = color[0]
    arr[..., 1] = color[1]
    arr[..., 2] = color[2]
    arr[..., 3] = alpha
    return Image.fromarray(arr, mode="RGBA")


def _make_vignette_and_bottom_fade(width: int, height: int) -> Image.Image:
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (xx / width - 0.5) * 2.0
    ny = (yy / height - 0.5) * 2.0
    radial = np.clip((nx * nx + ny * ny - 0.35) / 1.15, 0.0, 1.0)
    bottom = np.clip((yy / height - 0.62) / 0.38, 0.0, 1.0) ** 1.6
    combined = np.clip(radial * 0.58 + bottom * 0.52, 0.0, 0.78)
    arr = np.zeros((height, width, 4), dtype=np.uint8)
    arr[..., 3] = (combined * 255.0).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def _draw_energy_streaks(
    width: int,
    height: int,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
) -> Image.Image:
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    # Dynamic diagonal esports light slashes
    slashes = [
        ((-120, int(height * 0.78)), (int(width * 1.1), int(height * 0.14)), accent, 22, 90),
        ((-80, int(height * 0.88)), (int(width * 1.12), int(height * 0.28)), secondary, 12, 70),
        ((-60, int(height * 0.42)), (int(width * 0.95), int(height * -0.05)), accent, 14, 65),
        ((int(width * 0.15), int(height * 1.08)), (int(width * 1.15), int(height * 0.52)), secondary, 18, 60),
    ]
    for p1, p2, col, thickness, alpha in slashes:
        draw.line([p1, p2], fill=(col[0], col[1], col[2], alpha), width=thickness)

    return layer.filter(ImageFilter.GaussianBlur(radius=10))


def _style_cutout_with_outline_and_rim(
    cutout: Image.Image,
    *,
    accent: tuple[int, int, int],
    outline_color: tuple[int, int, int],
    is_true_cutout: bool,
) -> Image.Image:
    """Apply glowing studio aura, crisp creator sticker stroke, and neon edge rim-light."""
    # Boost subject clarity & punch
    rgb = cutout.convert("RGB")
    rgb = ImageEnhance.Contrast(rgb).enhance(1.13)
    rgb = ImageEnhance.Color(rgb).enhance(1.14)
    rgb = ImageEnhance.Sharpness(rgb).enhance(1.22)
    alpha = cutout.split()[3]
    enhanced = Image.merge("RGBA", (*rgb.split(), alpha))

    pad = 72
    w, h = enhanced.size
    canvas = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))

    # Place alpha onto padded canvas
    padded_alpha = Image.new("L", canvas.size, 0)
    padded_alpha.paste(alpha, (pad, pad))

    # 1. Soft Neon Back-Glow Halo
    glow_mask = padded_alpha.filter(ImageFilter.MaxFilter(25)).filter(ImageFilter.GaussianBlur(24))
    glow_layer = Image.new("RGBA", canvas.size, (*accent, 0))
    glow_layer.putalpha(glow_mask.point(lambda p: int(p * 0.78)))
    canvas = Image.alpha_composite(canvas, glow_layer)

    # 2. Crisp Creator Sticker Outline (smooth white/accent edge)
    stroke_size = 13 if is_true_cutout else 15
    stroke_mask = padded_alpha.filter(ImageFilter.MaxFilter(stroke_size)).filter(ImageFilter.GaussianBlur(1.2))
    stroke_mask = stroke_mask.point(lambda p: 255 if p > 80 else int(p * 3))
    stroke_layer = Image.new("RGBA", canvas.size, (*outline_color, 0))
    stroke_layer.putalpha(stroke_mask)
    canvas = Image.alpha_composite(canvas, stroke_layer)

    # 3. Main Subject Cutout
    subj_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    subj_layer.paste(enhanced, (pad, pad), enhanced)
    canvas = Image.alpha_composite(canvas, subj_layer)

    # 4. Physical Rim-Light Edge Tint wrapped onto subject edges
    eroded = padded_alpha.filter(ImageFilter.MinFilter(15)).filter(ImageFilter.GaussianBlur(5))
    rim_mask = ImageChops.subtract(padded_alpha, eroded)
    rim_layer = Image.new("RGBA", canvas.size, (*accent, 0))
    rim_layer.putalpha(rim_mask.point(lambda p: int(p * 0.42)))
    canvas = Image.alpha_composite(canvas, rim_layer)

    return canvas


def _split_hook_lines(hook_text: str) -> list[str]:
    """Split a 1-5 word hook into 1 or 2 punchy visual display lines."""
    clean = " ".join(hook_text.strip().upper().split())
    if not clean:
        return ["BHAI", "1V4?!"]
    words = clean.split(" ")
    if len(words) == 1:
        return [words[0]]
    if len(words) == 2:
        return [words[0], words[1]]
    mid = max(1, len(words) // 2)
    return [" ".join(words[:mid]), " ".join(words[mid:])]


def _render_3d_gradient_text_line(
    text: str,
    *,
    font_size: int,
    top_color: tuple[int, int, int],
    bot_color: tuple[int, int, int],
    extrude_color: tuple[int, int, int] = (14, 10, 18),
    stroke_width: int = 12,
    extrude_depth: int = 12,
    glow_color: tuple[int, int, int] | None = None,
) -> Image.Image:
    """Render a crisp 3D-extruded linear-gradient gaming text line on a transparent RGBA layer."""
    font = _load_display_font(font_size)
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bbox = dummy.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    tw = max(10, bbox[2] - bbox[0])
    th = max(10, bbox[3] - bbox[1])

    pad = 44 + extrude_depth
    cw = tw + pad * 2
    ch = th + pad * 2
    origin_x = pad - bbox[0]
    origin_y = pad - bbox[1]

    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    # 1. Wide Ambient Drop Shadow (eliminates need for any ugly black box behind text!)
    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.text(
        (origin_x + extrude_depth // 2, origin_y + extrude_depth + 8),
        text,
        font=font,
        fill=(0, 0, 0, 215),
        stroke_width=stroke_width + 6,
        stroke_fill=(0, 0, 0, 215),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=16))
    canvas = Image.alpha_composite(canvas, shadow)

    # 2. Optional Neon Outer Glow
    if glow_color:
        glow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.text(
            (origin_x, origin_y),
            text,
            font=font,
            fill=(*glow_color, 150),
            stroke_width=stroke_width + 8,
            stroke_fill=(*glow_color, 150),
        )
        glow = glow.filter(ImageFilter.GaussianBlur(radius=14))
        canvas = Image.alpha_composite(canvas, glow)

    # 3. Hard 3D Stepped Extrusion
    ext_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    edraw = ImageDraw.Draw(ext_layer)
    for step in range(extrude_depth, 0, -1):
        edraw.text(
            (origin_x + int(step * 0.45), origin_y + step),
            text,
            font=font,
            fill=(*extrude_color, 255),
            stroke_width=stroke_width,
            stroke_fill=(*extrude_color, 255),
        )
    canvas = Image.alpha_composite(canvas, ext_layer)

    # 4. Crisp Thick Black Outline
    outline_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(outline_layer)
    odraw.text(
        (origin_x, origin_y),
        text,
        font=font,
        fill=(8, 8, 12, 255),
        stroke_width=stroke_width,
        stroke_fill=(8, 8, 12, 255),
    )
    canvas = Image.alpha_composite(canvas, outline_layer)

    # 5. Linear Vertical Gradient Fill masked strictly to the glyph interior
    glyph_mask = Image.new("L", (cw, ch), 0)
    mdraw = ImageDraw.Draw(glyph_mask)
    mdraw.text((origin_x, origin_y), text, font=font, fill=255)

    t = np.linspace(0.0, 1.0, ch, dtype=np.float32)[:, None]
    y_lo = max(0, pad)
    y_hi = min(ch - 1, pad + th)
    grad_t = np.clip((np.arange(ch, dtype=np.float32)[:, None] - y_lo) / max(1, y_hi - y_lo), 0.0, 1.0)
    grad_rgb = np.zeros((ch, cw, 4), dtype=np.uint8)
    for c_idx in range(3):
        vals = top_color[c_idx] * (1.0 - grad_t) + bot_color[c_idx] * grad_t
        grad_rgb[..., c_idx] = np.broadcast_to(vals, (ch, cw)).astype(np.uint8)
    grad_rgb[..., 3] = np.array(glyph_mask, dtype=np.uint8)
    grad_img = Image.fromarray(grad_rgb, mode="RGBA")
    canvas = Image.alpha_composite(canvas, grad_img)

    # Trim excess transparent padding
    final_bbox = canvas.getbbox()
    return canvas.crop(final_bbox) if final_bbox else canvas


def _render_slanted_badge(
    text: str,
    *,
    bg_color: tuple[int, int, int],
    text_color: tuple[int, int, int] = (10, 12, 18),
    font_size: int = 40,
) -> Image.Image:
    """Create a sleek slanted esports parallelogram badge pill (e.g. '4K CLUTCH')."""
    font = _load_display_font(font_size)
    label = text.strip().upper()[:22]
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bbox = dummy.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]

    pad_x = 34
    pad_y = 14
    skew = 18
    w = tw + pad_x * 2 + skew
    h = th + pad_y * 2
    img = Image.new("RGBA", (w + 16, h + 16), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Drop shadow
    poly_shadow = [(skew + 6, 8), (w + 6, 8), (w - skew + 6, h + 8), (6, h + 8)]
    draw.polygon(poly_shadow, fill=(0, 0, 0, 190))

    # Main slanted pill
    poly = [(skew, 0), (w, 0), (w - skew, h), (0, h)]
    draw.polygon(poly, fill=(*bg_color, 255))
    draw.line([poly[0], poly[1], poly[2], poly[3], poly[0]], fill=(255, 255, 255, 200), width=3)

    tx = (w - tw) // 2
    ty = pad_y - bbox[1]
    draw.text((tx, ty), label, font=font, fill=(*text_color, 255))
    return img


def generate_cloudflare_flux_backdrop(
    *,
    account_id: str,
    api_token: str,
    prompt: str,
    aspect_ratio: str = "16:9",
) -> Image.Image:
    """
    Generate a dramatic Valorant esports background using Cloudflare Workers AI FLUX.1-schnell
    (10,000 free neurons/day on Cloudflare's Free Tier).
    """
    if not account_id.strip() or not api_token.strip():
        raise RuntimeError("Cloudflare Account ID and AI API Token are not configured.")

    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id.strip()}"
        "/ai/run/@cf/black-forest-labs/flux-1-schnell"
    )
    width, height = (1024, 576) if aspect_ratio == "16:9" else (576, 1024)
    with httpx.Client(timeout=45.0) as client:
        resp = client.post(
            url,
            headers={"Authorization": f"Bearer {api_token.strip()}"},
            json={
                "prompt": prompt,
                "steps": 4,
                "width": width,
                "height": height,
            },
        )
        data = resp.json()
        if resp.status_code != 200 or not data.get("success"):
            errs = data.get("errors") or resp.text
            raise RuntimeError(f"Cloudflare FLUX generation failed: {errs}")
        b64_img = data.get("result", {}).get("image")
        if not b64_img:
            raise RuntimeError("Cloudflare FLUX response missing result.image")
        return Image.open(io.BytesIO(base64.b64decode(b64_img))).convert("RGB")


def art_direct_thumbnail_with_gemini(
    *,
    gameplay_frame_path: Path,
    api_key: str,
    model: str = "gemini-4-hydrogen",
    language_style: str = "hinglish_gaming",
    existing_hook: str = "",
) -> dict[str, str]:
    """
    Use FREE-tier-compatible gemini-4-hydrogen as an AI Art Director to inspect the stream frame
    and suggest a viral Hinglish hook, slanted pill badge, style preset, and FLUX backdrop prompt.
    """
    from google import genai  # type: ignore

    schema = {
        "type": "object",
        "properties": {
            "hook_text": {"type": "string"},
            "badge_text": {"type": "string"},
            "recommended_style": {
                "type": "string",
                "enum": ["esports_crimson", "shock_reaction", "tactical_clean", "neon_hype"],
            },
            "flux_backdrop_prompt": {"type": "string"},
        },
        "required": ["hook_text", "badge_text", "recommended_style", "flux_backdrop_prompt"],
    }
    lang_note = (
        "Use natural punchy Indian Valorant Hinglish (e.g., 'BHAI 1v4?!', 'KYA SHOT THA!', 'ACE LIVE!')."
        if language_style == "hinglish_gaming"
        else "Use punchy global Valorant esports English (e.g., 'INSANE 1v4?!', 'RADIANT ACE!')."
    )
    prompt = (
        "You are an esports thumbnail art director for a Valorant streamer. Look at this stream screenshot. "
        f"{lang_note} "
        f"If existing_hook is provided ('{existing_hook}'), keep or sharpen it to strictly 2-3 huge bold words. "
        "Also suggest a 2-word badge_text (e.g., '4K CLUTCH', 'VALORANT LIVE', 'ACE?!'), pick the best color "
        "recommended_style matching the map/agent colors, and write a vivid 1-sentence flux_backdrop_prompt "
        "describing an explosive esports gaming background with NO text and NO humans."
    )
    client = genai.Client(
        api_key=api_key,
        http_options={"timeout": 25_000, "retry_options": {"attempts": 1}},
    )
    interaction = client.interactions.create(
        model=model,
        input=[
            {"type": "text", "text": prompt},
            {
                "type": "image",
                "mime_type": "image/jpeg",
                "data": base64.b64encode(gameplay_frame_path.read_bytes()).decode("utf-8"),
            },
        ],
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": schema,
        },
    )
    return json.loads(interaction.output_text or "{}")


def _make_top_cover_scrim(width: int, height: int) -> Image.Image:
    """Gentle dark gradient at top & bottom of 9:16 gameplay cover so top headline pops while center kill stays crisp."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (xx / width - 0.5) * 2.0
    ny = (yy / height - 0.5) * 2.0
    top_fade = np.clip((0.42 - yy / height) / 0.42, 0.0, 1.0) ** 1.45 * 0.68
    bot_fade = np.clip((yy / height - 0.74) / 0.26, 0.0, 1.0) ** 1.5 * 0.48
    edge_vig = np.clip((nx * nx + ny * ny - 0.55) / 1.15, 0.0, 1.0) * 0.32
    combined = np.clip(top_fade + bot_fade + edge_vig, 0.0, 0.78)
    arr = np.zeros((height, width, 4), dtype=np.uint8)
    arr[..., 3] = (combined * 255.0).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def compose_pro_esports_thumbnail(
    *,
    gameplay_frame_path: Path,
    facecam_frame_path: Path | None,
    output_path: Path,
    hook_text: str,
    aspect_ratio: str = "16:9",
    style_preset: str = "esports_crimson",
    badge_text: str = "",
    include_facecam: bool | None = None,
    use_ai_cutout: bool = True,
    cloudflare_account_id: str = "",
    cloudflare_api_token: str = "",
    use_cloudflare_flux_backdrop: bool = False,
    flux_prompt_override: str = "",
) -> tuple[Path, str]:
    """
    Build a high-CTR Valorant esports thumbnail or clean 9:16 cover:
      - For 9:16 Reels/Shorts Covers (include_facecam defaults to False):
        NO facecam! Crisp gameplay moment (kill/whiff) with subtle cinematic blur (radius=2.2),
        smooth top gradient scrim, and a bold catchy 3D headline + slanted badge cleanly over the top.
      - For 16:9 YouTube Thumbnails (include_facecam defaults to True):
        Optional Cloudflare FLUX.1-schnell AI backdrop OR depth-blurred gameplay + rembg AI Facecam
        cutout with creator outline & neon rim lighting + 3D tilted gradient typography.
    Returns (output_path, engine_summary).
    """
    palette = PALETTES.get(style_preset, PALETTES["esports_crimson"])
    w, h = (1920, 1080) if aspect_ratio == "16:9" else (1080, 1920)
    accent = palette["accent"]
    secondary = palette["secondary"]
    show_facecam = (aspect_ratio == "16:9") if include_facecam is None else bool(include_facecam)
    is_clean_gameplay_9x16 = aspect_ratio == "9:16" and not show_facecam
    engine_label = (
        "9:16 Gameplay Moment Cover (Subtle Blur + Top Hook)"
        if is_clean_gameplay_9x16
        else "Pro Esports Compositor (rembg AI Cutout)"
    )

    # ── 1. Backdrop (Real Gameplay Moment or Optional Cloudflare FLUX) ───────
    bg_img: Image.Image | None = None
    if use_cloudflare_flux_backdrop and cloudflare_account_id and cloudflare_api_token and not is_clean_gameplay_9x16:
        try:
            flux_prompt = flux_prompt_override.strip() or palette["flux_theme"]
            bg_img = generate_cloudflare_flux_backdrop(
                account_id=cloudflare_account_id,
                api_token=cloudflare_api_token,
                prompt=flux_prompt,
                aspect_ratio=aspect_ratio,
            )
            engine_label = "Cloudflare FLUX.1-schnell + rembg AI Cutout"
        except Exception as exc:
            logger.warning("Cloudflare FLUX backdrop fallback to real gameplay: %s", exc)

    if bg_img is None:
        bg_img = Image.open(gameplay_frame_path).convert("RGB")
        bg_img = _cover_resize(bg_img, w, h)
        # Subtle light blur on 9:16 gameplay covers so the kill/whiff remains clearly recognizable!
        bg_img = bg_img.filter(ImageFilter.GaussianBlur(radius=2.2 if is_clean_gameplay_9x16 else 6.0))
    else:
        bg_img = _cover_resize(bg_img, w, h)

    if is_clean_gameplay_9x16:
        bg_img = ImageEnhance.Contrast(bg_img).enhance(1.16)
        bg_img = ImageEnhance.Color(bg_img).enhance(1.22)
        bg_img = ImageEnhance.Brightness(bg_img).enhance(0.95)
        tint_overlay = Image.new("RGB", (w, h), palette["tint"])
        bg_img = Image.blend(bg_img, tint_overlay, alpha=0.10)
        canvas = bg_img.convert("RGBA")
        # Subtle accent glow behind top text area only + smooth top scrim
        top_glow = _make_radial_glow(w, h, (w * 0.50, h * 0.24), w * 0.62, accent, peak_alpha=0.38)
        canvas = Image.alpha_composite(canvas, top_glow)
        canvas = Image.alpha_composite(canvas, _make_top_cover_scrim(w, h))
    else:
        bg_img = ImageEnhance.Contrast(bg_img).enhance(1.22)
        bg_img = ImageEnhance.Color(bg_img).enhance(1.30)
        bg_img = ImageEnhance.Brightness(bg_img).enhance(0.84)
        tint_overlay = Image.new("RGB", (w, h), palette["tint"])
        bg_img = Image.blend(bg_img, tint_overlay, alpha=0.26)
        canvas = bg_img.convert("RGBA")

        # Diagonal Energy Beams + Radial Spotlights + Vignette
        canvas = Image.alpha_composite(canvas, _draw_energy_streaks(w, h, accent, secondary))
        if aspect_ratio == "16:9":
            glow_main = _make_radial_glow(w, h, (w * 0.28, h * 0.54), w * 0.42, accent, peak_alpha=0.68)
            glow_sec = _make_radial_glow(w, h, (w * 0.78, h * 0.48), w * 0.36, secondary, peak_alpha=0.35)
        else:
            glow_main = _make_radial_glow(w, h, (w * 0.50, h * 0.42), w * 0.68, accent, peak_alpha=0.72)
            glow_sec = _make_radial_glow(w, h, (w * 0.50, h * 0.66), w * 0.58, secondary, peak_alpha=0.36)
        canvas = Image.alpha_composite(canvas, glow_main)
        canvas = Image.alpha_composite(canvas, glow_sec)
        canvas = Image.alpha_composite(canvas, _make_vignette_and_bottom_fade(w, h))

    # ── 3. AI Facecam Cutout (ONLY when show_facecam=True) ───────────────────
    if show_facecam and facecam_frame_path and facecam_frame_path.exists():
        cutout_raw, is_true_cutout = cutout_facecam_subject(
            facecam_frame_path, use_ai_rembg=use_ai_cutout
        )
        if not is_true_cutout and use_ai_cutout:
            engine_label = engine_label.replace("rembg AI Cutout", "Portrait Card")

        cw, ch = cutout_raw.size
        if aspect_ratio == "16:9":
            # Prominent left-third streamer portrait anchored to bottom edge
            target_h = int(h * (0.86 if is_true_cutout else 0.68))
            scale = min(target_h / max(ch, 1), (w * 0.48) / max(cw, 1))
            nw, nh = max(80, int(cw * scale)), max(80, int(ch * scale))
            resized_cut = cutout_raw.resize((nw, nh), Image.Resampling.LANCZOS)
            styled_cut = _style_cutout_with_outline_and_rim(
                resized_cut,
                accent=accent,
                outline_color=palette["outline"],
                is_true_cutout=is_true_cutout,
            )
            sx, sy = styled_cut.size
            pos_x = max(-20, int(w * 0.25 - sx / 2))
            pos_y = h - sy + 52 if is_true_cutout else (h - sy) // 2
            canvas.alpha_composite(styled_cut, (pos_x, pos_y))
        else:
            # 9:16: Upper-center strictly inside the 1:1 Instagram Profile Grid safe zone (y=420..1500)
            target_h = int(h * (0.35 if is_true_cutout else 0.28))
            scale = min(target_h / max(ch, 1), (w * 0.78) / max(cw, 1))
            nw, nh = max(80, int(cw * scale)), max(80, int(ch * scale))
            resized_cut = cutout_raw.resize((nw, nh), Image.Resampling.LANCZOS)
            styled_cut = _style_cutout_with_outline_and_rim(
                resized_cut,
                accent=accent,
                outline_color=palette["outline"],
                is_true_cutout=is_true_cutout,
            )
            sx, sy = styled_cut.size
            pos_x = (w - sx) // 2
            pos_y = 365
            canvas.alpha_composite(styled_cut, (pos_x, pos_y))

    # ── 4. Pro 3D Tilted Gradient Typography + Slanted Esports Badge ─────────
    lines = _split_hook_lines(hook_text)
    pill_label = badge_text.strip() or palette["badge_default"]

    if aspect_ratio == "16:9":
        text_zone_x = int(w * 0.46)
        text_zone_w = w - text_zone_x - 64
        rendered_lines: list[Image.Image] = []
        for idx, line in enumerate(lines):
            is_hero = idx == len(lines) - 1
            base_size = 215 if is_hero else 165
            # Shrink font cleanly if line is long
            if len(line) > 8:
                base_size = int(base_size * min(1.0, 9.2 / len(line)))
            line_img = _render_3d_gradient_text_line(
                line,
                font_size=max(96, base_size),
                top_color=palette["line2_top"] if is_hero else palette["line1_top"],
                bot_color=palette["line2_bot"] if is_hero else palette["line1_bot"],
                stroke_width=13,
                extrude_depth=14,
                glow_color=accent if is_hero else None,
            )
            if line_img.width > text_zone_w:
                ratio = text_zone_w / line_img.width
                line_img = line_img.resize(
                    (text_zone_w, max(40, int(line_img.height * ratio))),
                    Image.Resampling.LANCZOS,
                )
            rendered_lines.append(line_img)

        badge_img = _render_slanted_badge(pill_label, bg_color=accent, font_size=42)
        total_h = badge_img.height + 18 + sum(im.height for im in rendered_lines) - (len(rendered_lines) - 1) * 20
        stack = Image.new("RGBA", (text_zone_w + 80, total_h + 80), (0, 0, 0, 0))

        curr_y = 30
        stack.alpha_composite(badge_img, ((stack.width - badge_img.width) // 2, curr_y))
        curr_y += badge_img.height + 16
        for im in rendered_lines:
            stack.alpha_composite(im, ((stack.width - im.width) // 2, curr_y))
            curr_y += im.height - 20

        tilted = stack.rotate(4.5, resample=Image.Resampling.BICUBIC, expand=True)
        px = text_zone_x + (text_zone_w - tilted.width) // 2
        py = (h - tilted.height) // 2
        canvas.alpha_composite(tilted, (px, py))
    else:
        # 9:16: Keep huge 3D Hinglish text squarely inside the lower half of the 1:1 grid safe zone (y=1020..1490)
        text_zone_w = w - 88
        rendered_lines = []
        for idx, line in enumerate(lines):
            is_hero = idx == len(lines) - 1
            base_size = 188 if is_hero else 136
            if len(line) > 8:
                base_size = int(base_size * min(1.0, 8.8 / len(line)))
            line_img = _render_3d_gradient_text_line(
                line,
                font_size=max(84, base_size),
                top_color=palette["line2_top"] if is_hero else palette["line1_top"],
                bot_color=palette["line2_bot"] if is_hero else palette["line1_bot"],
                stroke_width=12,
                extrude_depth=12,
                glow_color=accent if is_hero else None,
            )
            if line_img.width > text_zone_w:
                ratio = text_zone_w / line_img.width
                line_img = line_img.resize(
                    (text_zone_w, max(40, int(line_img.height * ratio))),
                    Image.Resampling.LANCZOS,
                )
            rendered_lines.append(line_img)

        badge_img = _render_slanted_badge(pill_label, bg_color=accent, font_size=36)
        total_h = badge_img.height + 12 + sum(im.height for im in rendered_lines) - (len(rendered_lines) - 1) * 18
        stack = Image.new("RGBA", (text_zone_w + 60, total_h + 60), (0, 0, 0, 0))

        curr_y = 24
        stack.alpha_composite(badge_img, ((stack.width - badge_img.width) // 2, curr_y))
        curr_y += badge_img.height + 10
        for im in rendered_lines:
            stack.alpha_composite(im, ((stack.width - im.width) // 2, curr_y))
            curr_y += im.height - 18

        tilted = stack.rotate(3.0 if is_clean_gameplay_9x16 else 3.5, resample=Image.Resampling.BICUBIC, expand=True)
        px = (w - tilted.width) // 2
        if is_clean_gameplay_9x16:
            # Place catchy headline cleanly OVER THE TOP (upper 1:1 grid area) so center kill/whiff is unobstructed!
            py = max(290, 460 - tilted.height // 4)
        else:
            py = min(1520 - tilted.height, 1035)
        canvas.alpha_composite(tilted, (px, py))

    # ── 5. Subtle Neon Frame Accent Lines (Top/Bottom Esports Trim) ──────────
    trim = ImageDraw.Draw(canvas)
    trim.rectangle([(0, 0), (w, 8)], fill=(*accent, 235))
    trim.rectangle([(0, h - 8), (w, h)], fill=(*secondary, 220))

    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(output_path), format="JPEG", quality=94, optimize=True)
    return output_path, engine_label
