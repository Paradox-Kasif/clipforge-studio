"""Custom image, brand logo, and copyright text overlays for 9:16 vertical clips."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..config import DATA_DIR
from ..models import VideoOverlayItem

logger = logging.getLogger(__name__)

CANVAS_W = 1080
CANVAS_H = 1920
ALLOWED_EXTENSIONS = {".png", ".webp", ".jpg", ".jpeg"}


def get_overlay_assets_dir() -> Path:
    d = DATA_DIR / "assets" / "overlays"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class PreparedOverlay:
    """Resolved, pre-sized RGBA PNG ready for direct FFmpeg overlay."""

    path: Path
    x: int
    y: int
    width: int
    height: int
    start: float | None = None
    end: float | None = None


def sanitize_asset_filename(original_name: str) -> str:
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Only .png, .webp, .jpg, and .jpeg images are supported.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(original_name).stem).strip("_")[:40] or "asset"
    stamp = int(time.time() * 1000) % 1_000_000
    return f"{stem}_{stamp}{ext}"


def save_overlay_asset(original_name: str, raw_bytes: bytes) -> dict[str, Any]:
    """Validate and save an uploaded brand logo / custom image into DATA_DIR/assets/overlays."""
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(raw_bytes) > 15 * 1024 * 1024:
        raise ValueError("Image must be under 15 MB.")

    safe_name = sanitize_asset_filename(original_name)
    assets_dir = get_overlay_assets_dir()
    dest = assets_dir / safe_name
    dest.write_bytes(raw_bytes)

    try:
        with Image.open(dest) as im:
            im.verify()
        with Image.open(dest) as im:
            w, h = im.size
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise ValueError(f"Invalid image file: {exc}") from exc

    return {
        "filename": safe_name,
        "label": Path(original_name).stem[:40],
        "width": w,
        "height": h,
        "size_kb": round(dest.stat().st_size / 1024.0, 1),
        "url": f"/api/settings/overlays/file/{safe_name}",
    }


def list_overlay_assets() -> list[dict[str, Any]]:
    """Return all uploaded custom overlay images sorted newest-first."""
    assets_dir = get_overlay_assets_dir()
    items: list[dict[str, Any]] = []
    files = sorted(
        (p for p in assets_dir.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_EXTENSIONS),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for p in files:
        try:
            with Image.open(p) as im:
                w, h = im.size
        except Exception:
            continue
        items.append(
            {
                "filename": p.name,
                "label": re.sub(r"_\d{1,6}$", "", p.stem).replace("_", " ").strip() or p.stem,
                "width": w,
                "height": h,
                "size_kb": round(p.stat().st_size / 1024.0, 1),
                "url": f"/api/settings/overlays/file/{p.name}",
            }
        )
    return items


def resolve_overlay_asset_path(filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    p = get_overlay_assets_dir() / filename
    return p if p.is_file() else None


def delete_overlay_asset(filename: str) -> bool:
    p = resolve_overlay_asset_path(filename)
    if not p:
        return False
    p.unlink(missing_ok=True)
    return True


def _parse_hex_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(cleaned) != 6:
        return (255, 255, 255)
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def _load_watermark_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_name in ("segoeuib.ttf", "arialbd.ttf", "ariblk.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(font_name, size_px)
        except OSError:
            continue
    return ImageFont.load_default()


def _apply_opacity(rgba: Image.Image, opacity: float) -> Image.Image:
    op = max(0.05, min(1.0, float(opacity)))
    if op >= 0.995:
        return rgba
    arr = np.array(rgba, dtype=np.uint8)
    arr[:, :, 3] = np.clip(np.round(arr[:, :, 3].astype(np.float32) * op), 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def _render_text_overlay_png(
    text: str,
    *,
    scale: float,
    color_hex: str,
    opacity: float,
    dst_png: Path,
) -> tuple[int, int]:
    """Render a crisp anti-aliased copyright/brand watermark PNG with subtle shadow."""
    clean = text.strip()[:80]
    # Map normalized scale (0.08..0.75) to sensible 1080p font size (~24px..96px)
    font_size = max(22, min(104, int(round(18 + scale * 125))))
    font = _load_watermark_font(font_size)

    dummy = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    d0 = ImageDraw.Draw(dummy)
    bbox = d0.textbbox((0, 0), clean, font=font, stroke_width=2)
    tw = max(16, int(bbox[2] - bbox[0]))
    th = max(16, int(bbox[3] - bbox[1]))

    pad_x = 14
    pad_y = 10
    out_w = ((tw + pad_x * 2 + 1) // 2) * 2
    out_h = ((th + pad_y * 2 + 1) // 2) * 2
    out_w = min(CANVAS_W - 24, out_w)

    img = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    tx = pad_x - int(bbox[0])
    ty = pad_y - int(bbox[1])

    # Crisp dark drop offset for contrast without hazy glow
    draw.text((tx + 2, ty + 2), clean, font=font, fill=(8, 10, 16, 175))
    r, g, b = _parse_hex_rgb(color_hex)
    draw.text(
        (tx, ty),
        clean,
        font=font,
        fill=(r, g, b, 255),
        stroke_width=2,
        stroke_fill=(10, 12, 18, 210),
    )
    img = _apply_opacity(img, opacity)
    dst_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst_png, format="PNG")
    return out_w, out_h


def _render_image_overlay_png(
    src_path: Path,
    *,
    scale: float,
    opacity: float,
    dst_png: Path,
) -> tuple[int, int]:
    """Lanczos-resize uploaded logo/image preserving alpha transparency and apply opacity."""
    target_w = max(36, min(int(CANVAS_W * 0.85), int(round(CANVAS_W * scale))))
    max_h = int(CANVAS_H * 0.55)
    with Image.open(src_path) as im:
        rgba = im.convert("RGBA")
        ratio = min(target_w / max(rgba.width, 1), max_h / max(rgba.height, 1))
        new_w = max(8, ((int(round(rgba.width * ratio)) + 1) // 2) * 2)
        new_h = max(8, ((int(round(rgba.height * ratio)) + 1) // 2) * 2)
        resized = rgba.resize((new_w, new_h), Image.Resampling.LANCZOS)

    final_im = _apply_opacity(resized, opacity)
    dst_png.parent.mkdir(parents=True, exist_ok=True)
    final_im.save(dst_png, format="PNG")
    return new_w, new_h


def prepare_video_overlays(
    overlays: list[VideoOverlayItem],
    *,
    clip_duration_sec: float,
    out_dir: Path,
) -> list[PreparedOverlay]:
    """Convert enabled VideoOverlayItems into exact-pixel RGBA PNGs for FFmpeg rendering."""
    prepared: list[PreparedOverlay] = []
    if not overlays:
        return prepared

    out_dir.mkdir(parents=True, exist_ok=True)
    for idx, item in enumerate(overlays):
        if not item.enabled:
            continue

        start = float(item.start_sec) if item.start_sec is not None else None
        end = float(item.end_sec) if item.end_sec is not None else None
        if start is not None and start >= clip_duration_sec:
            continue
        if end is not None and start is not None and end <= start:
            continue
        if end is not None:
            end = min(clip_duration_sec, end)

        dst_png = out_dir / f"overlay_{idx:02d}_{re.sub(r'[^A-Za-z0-9_-]', '', item.id)[:16] or idx}.png"

        try:
            if item.kind == "text":
                if not item.text.strip():
                    continue
                ow, oh = _render_text_overlay_png(
                    item.text,
                    scale=item.scale,
                    color_hex=item.color,
                    opacity=item.opacity,
                    dst_png=dst_png,
                )
            else:
                src = resolve_overlay_asset_path(item.asset_filename or "")
                if src is None:
                    logger.warning("Overlay asset missing for item %s: %s", item.id, item.asset_filename)
                    continue
                ow, oh = _render_image_overlay_png(
                    src,
                    scale=item.scale,
                    opacity=item.opacity,
                    dst_png=dst_png,
                )
        except Exception as exc:
            logger.warning("Skipping overlay %s: %s", item.id, exc)
            continue

        x_px = int(round(item.x * CANVAS_W))
        y_px = int(round(item.y * CANVAS_H))
        x_px = max(0, min(CANVAS_W - ow, x_px))
        y_px = max(0, min(CANVAS_H - oh, y_px))
        prepared.append(
            PreparedOverlay(
                path=dst_png,
                x=x_px,
                y=y_px,
                width=ow,
                height=oh,
                start=round(start, 3) if start is not None else None,
                end=round(end, 3) if end is not None else None,
            )
        )

    return prepared
