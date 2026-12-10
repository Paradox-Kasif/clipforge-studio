"""Emotion-matched cat meme stickers anchored right around the invoking caption word.

The sticker library lives in data/assets/cat_memes/<emotion>/*.webp with an index.json
mapping emotion -> relative file list. Each caption chunk (same chunking as the ASS
captions) is matched to an emotion by Hinglish/English keywords; matched chunks get a
compact, subtly outlined cutout sticker positioned snugly above the exact word that
triggered the meme.
"""

from __future__ import annotations

import json
import logging
import random
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFont
from scipy import ndimage

from ..models import CaptionSegment, CaptionStyle, CaptionWord
from .captions import expand_segments_to_words

logger = logging.getLogger(__name__)

CANVAS_W = 1080
CANVAS_H = 1920
EDGE_PAD = 24

# Empirically calibrated against libass on 1080x1920 (ASS Fontsize includes internal leading,
# so rendered horizontal glyph width is ~0.75x Pillow's truetype getlength at the same size).
LIBASS_WIDTH_SCALE = 0.75
LIBASS_CAP_HEIGHT_RATIO = 0.90

# Width-to-height ceiling so wide cat images stay compact and never dominate the frame.
MAX_ASPECT_WIDTH_RATIO = 0.96
OUTLINE_PAD_PX = 4

EMOTIONS = (
    "happy", "sad", "angry", "shocked", "cool",
    "confused", "judging", "sleepy", "silly", "cute",
)

# Keyword -> emotion. Multi-word phrases are matched on consecutive chunk words.
# Order matters: earlier emotions win ties.
EMOTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "shocked": (
        "no way", "what", "wtf", "omg", "oh my god", "how", "kya", "kaise", "arey", "arre",
        "are bhai", "bhai bhai", "insane", "crazy", "unbelievable", "holy", "wait",
        "sheesh", "pagal", "impossible", "bro what", "ye kya",
    ),
    "cool": (
        "ace", "clutch", "4k", "3k", "5k", "easy", "ez", "one tap", "headshot", "too good",
        "op", "goat", "pro", "king", "boss", "flick", "tap", "diff", "smurf", "carry",
    ),
    "angry": (
        "rage", "angry", "hate", "trash", "noob", "stupid", "idiot", "bakwas", "chutiya",
        "pagal hai", "gussa", "report", "griefing", "throw", "throwing", "toxic",
        "kill him", "mar", "maro", "maaro", "chal hat", "shut up",
    ),
    "sad": (
        "sad", "died", "dead", "dying", "lost", "lose", "losing", "rip", "gg", "nahi",
        "nooo", "noo", "why", "kyu", "kyun", "missed", "miss", "whiffed", "unlucky",
        "cry", "crying", "dukh", "barbaad", "khatam",
    ),
    "happy": (
        "lets go", "let's go", "yes", "yay", "nice", "win", "won", "gg ez", "haha",
        "hahaha", "lol", "lmao", "maza", "mast", "badhiya", "shabash", "love it",
        "thank you", "thanks", "dhanyavad", "yess", "wohoo", "woohoo",
    ),
    "confused": (
        "huh", "kya hua", "what happened", "where", "kahan", "kidhar", "confused",
        "samajh", "idk", "i don't know", "pata nahi", "who", "kaun", "kon",
    ),
    "judging": (
        "really", "seriously", "bruh", "bro", "sure", "okay", "achha", "acha", "hmm",
        "matlab", "nice try", "ok buddy", "sach mein",
    ),
    "silly": (
        "funny", "lmao", "bhaag", "run", "bhago", "dance", "chicken", "bot", "potato",
        "whiff", "oops", "fail", "noob moment", "kya kar raha", "ullu",
    ),
    "sleepy": (
        "sleep", "sleepy", "tired", "boring", "neend", "so jao", "afk", "zzz", "slow",
    ),
    "cute": (
        "cute", "aww", "baby", "sweet", "pyaar", "love", "please", "plz", "pls", "sorry",
    ),
}

EVENT_FALLBACK_EMOTION = {
    "ace": "cool",
    "clutch": "cool",
    "multi_kill": "cool",
    "multikill": "cool",
    "4k": "cool",
    "3k": "cool",
    "funny": "silly",
    "whiff": "silly",
    "fail": "sad",
    "death": "sad",
}


@dataclass
class StickerPlacement:
    path: Path
    emotion: str
    start: float  # seconds relative to rendered clip start
    end: float
    x: int
    y: int
    height: int
    width: int = 0
    has_alpha: bool = False
    pre_rendered: bool = False
    trigger_word: str = ""


def _tokenize_with_indices(words: list[str]) -> list[tuple[str, int]]:
    """Map normalized sub-tokens back to their original chunk word index."""
    out: list[tuple[str, int]] = []
    for idx, raw in enumerate(words):
        cleaned = re.sub(r"[^a-z0-9']+", " ", raw.lower()).strip()
        for part in cleaned.split():
            if part:
                out.append((part, idx))
    return out


def classify_emotion_with_span(words: list[str]) -> tuple[str | None, int | None, int | None]:
    """Return (emotion, start_word_idx, end_word_idx) for the strongest matching keyword."""
    indexed = _tokenize_with_indices(words)
    if not indexed:
        return None, None, None
    tokens = [t for t, _ in indexed]
    n_tok = len(tokens)

    best_emotion: str | None = None
    best_hits = 0
    best_span: tuple[int, int] | None = None

    for emotion, keywords in EMOTION_KEYWORDS.items():
        hits = 0
        first_span: tuple[int, int] | None = None
        for kw in keywords:
            kw_parts = kw.split()
            k_len = len(kw_parts)
            if k_len == 0 or k_len > n_tok:
                continue
            for pos in range(n_tok - k_len + 1):
                if tokens[pos : pos + k_len] == kw_parts:
                    hits += 1
                    span = (indexed[pos][1], indexed[pos + k_len - 1][1])
                    if first_span is None:
                        first_span = span
                    break
        if hits > best_hits:
            best_hits = hits
            best_emotion = emotion
            best_span = first_span

    if best_emotion is None or best_span is None:
        return None, None, None
    return best_emotion, best_span[0], best_span[1]


def classify_emotion(text: str) -> str | None:
    """Return the best-matching emotion for a caption chunk, or None."""
    emotion, _, _ = classify_emotion_with_span(text.split())
    return emotion


def load_sticker_library(library_dir: Path) -> dict[str, list[Path]]:
    """Load emotion -> sticker paths, from index.json if present, else folder scan."""
    library: dict[str, list[Path]] = {}
    if not library_dir.is_dir():
        return library
    index_file = library_dir / "index.json"
    if index_file.exists():
        try:
            data = json.loads(index_file.read_text(encoding="utf-8"))
            for emotion, files in data.items():
                paths = [library_dir / f for f in files if (library_dir / f).exists()]
                if paths:
                    library[emotion] = paths
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Could not read sticker index %s: %s", index_file, exc)
    if not library:
        for emotion in EMOTIONS:
            folder = library_dir / emotion
            if folder.is_dir():
                paths = sorted(
                    p for p in folder.iterdir()
                    if p.suffix.lower() in {".webp", ".png", ".jpg", ".jpeg"}
                )
                if paths:
                    library[emotion] = paths
    return library


_FONT_FILES = {
    "arial black": "ariblk.ttf",
    "arial": "arialbd.ttf",
    "impact": "impact.ttf",
    "verdana": "verdanab.ttf",
}


def _load_pil_font(style: CaptionStyle) -> ImageFont.FreeTypeFont | None:
    font_file = _FONT_FILES.get(style.font_name.strip().lower())
    if font_file:
        try:
            return ImageFont.truetype(font_file, style.font_size)
        except OSError:
            return None
    return None


def _measure_ass_width(text: str, style: CaptionStyle) -> int:
    """Estimate actual libass rendered horizontal width in 1080p canvas pixels."""
    if not text:
        return 0
    font = _load_pil_font(style)
    if font is not None:
        return int(round(font.getlength(text) * LIBASS_WIDTH_SCALE))
    return int(round(len(text) * style.font_size * 0.48))


def _target_box(sticker_height: int) -> tuple[int, int]:
    """Compact (max_w, max_h) bounds so wide cat images never oversize."""
    max_h = max(48, int(sticker_height))
    max_w = max(48, int(round(max_h * MAX_ASPECT_WIDTH_RATIO)))
    return max_w, max_h


def _inspect_sticker(path: Path, sticker_height: int) -> tuple[int, int, bool]:
    """Return (rendered_w, rendered_h, has_transparency) inside compact bounds."""
    max_w, max_h = _target_box(sticker_height)
    try:
        with Image.open(path) as im:
            w, h = im.size
            has_alpha = (
                "A" in im.mode
                and im.getchannel("A").getextrema()[0] < 250
            )
        scale = min(max_w / max(w, 1), max_h / max(h, 1))
        new_w = max(8, int(round(w * scale)))
        new_h = max(8, int(round(h * scale)))
        out_w = ((new_w + OUTLINE_PAD_PX * 2 + 1) // 2) * 2
        out_h = ((new_h + OUTLINE_PAD_PX * 2 + 1) // 2) * 2
        return out_w, out_h, has_alpha
    except OSError:
        even = ((max_h + 1) // 2) * 2
        return even, even, False


def prepare_outlined_sticker(
    src_path: Path,
    sticker_height: int,
    dst_png: Path,
) -> tuple[int, int]:
    """Resize sticker inside compact bounds and add a slight, shy non-glow contrast outline.

    Uses exact Euclidean distance from the silhouette to render:
      - a ~1.9px muted matte off-white inner edge (#E8ECF2 @ 74%) for separation on dark areas
      - a ~1.0px hairline matte charcoal outer edge (#0C0F16 @ 46%) for separation on bright areas
    Zero blur, zero neon, zero glow.
    """
    max_w, max_h = _target_box(sticker_height)
    with Image.open(src_path) as im:
        rgba = im.convert("RGBA")
        scale = min(max_w / max(rgba.width, 1), max_h / max(rgba.height, 1))
        new_w = max(8, int(round(rgba.width * scale)))
        new_h = max(8, int(round(rgba.height * scale)))
        rgba = rgba.resize((new_w, new_h), Image.Resampling.LANCZOS)

    out_w = ((new_w + OUTLINE_PAD_PX * 2 + 1) // 2) * 2
    out_h = ((new_h + OUTLINE_PAD_PX * 2 + 1) // 2) * 2
    ox = (out_w - new_w) // 2
    oy = (out_h - new_h) // 2

    canvas = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    canvas.paste(rgba, (ox, oy))
    arr = np.asarray(canvas, dtype=np.float32)
    fg_rgb = arr[:, :, :3]
    fg_a = arr[:, :, 3] / 255.0

    # Exact Euclidean distance outside the cat silhouette (sharp anti-aliased edge, no bloom)
    solid = fg_a >= 0.42
    dist = ndimage.distance_transform_edt(~solid)

    inner_a = np.clip((2.1 - dist) / 0.7, 0.0, 1.0) * 0.74
    outer_a = np.clip((3.0 - dist) / 0.65, 0.0, 1.0) * 0.46

    def _over(
        dst_rgb: np.ndarray,
        dst_a: np.ndarray,
        src_rgb: np.ndarray,
        src_a: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        out_a = src_a + dst_a * (1.0 - src_a)
        safe = np.where(out_a > 1e-6, out_a, 1.0)[..., None]
        out_rgb = (
            src_rgb * src_a[..., None] + dst_rgb * (dst_a * (1.0 - src_a))[..., None]
        ) / safe
        return out_rgb, out_a

    base_rgb = np.zeros((out_h, out_w, 3), dtype=np.float32)
    base_a = np.zeros((out_h, out_w), dtype=np.float32)
    dark_col = np.array([12.0, 15.0, 22.0], dtype=np.float32).reshape(1, 1, 3)
    light_col = np.array([232.0, 236.0, 242.0], dtype=np.float32).reshape(1, 1, 3)

    comp_rgb, comp_a = _over(base_rgb, base_a, dark_col, outer_a)
    comp_rgb, comp_a = _over(comp_rgb, comp_a, light_col, inner_a)
    comp_rgb, comp_a = _over(comp_rgb, comp_a, fg_rgb, fg_a)

    out_arr = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    out_arr[:, :, :3] = np.clip(np.round(comp_rgb), 0, 255).astype(np.uint8)
    out_arr[:, :, 3] = np.clip(np.round(comp_a * 255.0), 0, 255).astype(np.uint8)
    out_arr[out_arr[:, :, 3] == 0, :3] = 0

    dst_png.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(out_arr, mode="RGBA").save(dst_png, format="PNG")
    return out_w, out_h


def _place_near_word(
    display_words: list[str],
    word_start_idx: int,
    word_end_idx: int,
    sticker_w: int,
    sticker_h: int,
    style: CaptionStyle,
    gap_y: int = 8,
) -> tuple[int, int]:
    """Anchor sticker snugly above the exact invoking word in the centered caption line."""
    full_line = " ".join(display_words)
    full_w = _measure_ass_width(full_line, style)
    line_left = (CANVAS_W - full_w) // 2

    s_idx = max(0, min(word_start_idx, len(display_words) - 1))
    e_idx = max(s_idx, min(word_end_idx, len(display_words) - 1))

    prefix = (" ".join(display_words[:s_idx]) + " ") if s_idx > 0 else ""
    target_phrase = " ".join(display_words[s_idx : e_idx + 1])

    prefix_w = _measure_ass_width(prefix, style)
    target_w = _measure_ass_width(target_phrase, style)
    word_cx = line_left + prefix_w + target_w // 2

    text_top = CANVAS_H - style.margin_bottom - int(round(style.font_size * LIBASS_CAP_HEIGHT_RATIO))
    x = max(EDGE_PAD, min(CANVAS_W - EDGE_PAD - sticker_w, word_cx - sticker_w // 2))
    y = max(EDGE_PAD, text_top - sticker_h - gap_y)
    return x, y


def plan_meme_stickers(
    segments: list[CaptionSegment],
    *,
    library_dir: str | Path,
    style: CaptionStyle | None = None,
    trim_offset_sec: float = 0.0,
    clip_duration_sec: float | None = None,
    sticker_height: int = 132,
    min_gap_sec: float = 2.5,
    max_stickers: int = 8,
    event_type: str = "",
    peak_rel_sec: float | None = None,
    seed: int | None = None,
    prepare_dir: str | Path | None = None,
) -> list[StickerPlacement]:
    """Pick emotion-matched stickers anchored right around the invoking caption word."""
    style = style or CaptionStyle()
    library = load_sticker_library(Path(library_dir))
    if not library:
        logger.info("Cat meme sticker library not found or empty at %s", library_dir)
        return []

    # Rebuild the same shifted word chunks the ASS captions use
    words: list[CaptionWord] = []
    for w in expand_segments_to_words(segments):
        s, e = w.start - trim_offset_sec, w.end - trim_offset_sec
        if e <= 0.0 or (clip_duration_sec is not None and s >= clip_duration_sec):
            continue
        s = max(0.0, s)
        if clip_duration_sec is not None:
            e = min(clip_duration_sec, e)
        words.append(CaptionWord(word=w.word, start=s, end=max(e, s + 0.08)))

    chunk_size = max(1, style.words_per_line)
    chunks = [words[i : i + chunk_size] for i in range(0, len(words), chunk_size)]
    chunks = [c for c in chunks if c]
    if not chunks:
        return []

    rng = random.Random(seed)
    used: set[Path] = set()
    prep_root = Path(prepare_dir) if prepare_dir else None
    seq = 0

    def pick(emotion: str) -> Path | None:
        pool = library.get(emotion) or []
        fresh = [p for p in pool if p not in used]
        choice = rng.choice(fresh or pool) if pool else None
        if choice:
            used.add(choice)
        return choice

    def build(
        chunk: list[CaptionWord],
        emotion: str,
        w_start: int,
        w_end: int,
        next_chunk_start: float | None = None,
    ) -> StickerPlacement | None:
        nonlocal seq
        src_path = pick(emotion)
        if src_path is None:
            return None

        s_idx = max(0, min(w_start, len(chunk) - 1))
        e_idx = max(s_idx, min(w_end, len(chunk) - 1))

        # Keep sticker synced strictly to the caption line containing the invoking word
        line_start = chunk[0].start
        line_end = chunk[-1].end
        if next_chunk_start is not None and next_chunk_start >= line_end:
            # Never bleed into the next caption line; fill small pause up to next line if short
            max_end = min(next_chunk_start, line_end + 0.45)
        else:
            max_end = max(line_end, line_start + 1.15)
        if clip_duration_sec is not None:
            max_end = min(max_end, clip_duration_sec)

        word_start = max(line_start, chunk[s_idx].start - 0.08)
        # Snap to the invoking word if it leaves >= 0.75s on screen, else appear with its line
        start = word_start if (max_end - word_start) >= 0.75 else line_start
        end = max_end
        if end - start < 0.35:
            return None

        display_words = [w.word.upper() if style.uppercase else w.word for w in chunk]
        trigger_text = " ".join(chunk[i].word for i in range(s_idx, e_idx + 1))

        out_path = src_path
        pre_rendered = False
        if prep_root is not None:
            seq += 1
            prepared_png = prep_root / f"sticker_{seq:02d}_{emotion}.png"
            sw, sh = prepare_outlined_sticker(src_path, sticker_height, prepared_png)
            out_path = prepared_png
            has_alpha = True
            pre_rendered = True
        else:
            sw, sh, has_alpha = _inspect_sticker(src_path, sticker_height)

        x, y = _place_near_word(display_words, s_idx, e_idx, sw, sh, style)
        return StickerPlacement(
            path=out_path,
            emotion=emotion,
            start=round(start, 3),
            end=round(end, 3),
            x=x,
            y=y,
            height=sh,
            width=sw,
            has_alpha=has_alpha,
            pre_rendered=pre_rendered,
            trigger_word=trigger_text,
        )

    placements: list[StickerPlacement] = []
    last_end = -1e9
    for chunk_idx, chunk in enumerate(chunks):
        if len(placements) >= max_stickers:
            break
        emotion, w_start, w_end = classify_emotion_with_span([w.word for w in chunk])
        if not emotion or w_start is None or w_end is None:
            continue
        if chunk[0].start - last_end < min_gap_sec:
            continue
        nxt_start = chunks[chunk_idx + 1][0].start if (chunk_idx + 1) < len(chunks) else None
        placed = build(chunk, emotion, w_start, w_end, next_chunk_start=nxt_start)
        if placed:
            placements.append(placed)
            last_end = placed.end

    # Nothing matched: drop one sticker on the caption line nearest the hype peak
    if not placements:
        fallback = EVENT_FALLBACK_EMOTION.get((event_type or "").strip().lower(), "shocked")
        target = peak_rel_sec if peak_rel_sec is not None else chunks[len(chunks) // 2][0].start
        nearest_idx = min(range(len(chunks)), key=lambda i: abs(chunks[i][0].start - target))
        nearest = chunks[nearest_idx]
        nxt_start = chunks[nearest_idx + 1][0].start if (nearest_idx + 1) < len(chunks) else None
        mid_idx = len(nearest) // 2
        placed = build(nearest, fallback, mid_idx, mid_idx, next_chunk_start=nxt_start)
        if placed:
            placements.append(placed)

    return placements
