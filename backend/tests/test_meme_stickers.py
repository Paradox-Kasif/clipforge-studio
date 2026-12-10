"""Cat meme sticker emotion matching, trigger-word placement, shy outline, and render tests."""

from pathlib import Path

import numpy as np
from PIL import Image

from app.models import CaptionSegment, CaptionStyle, LayoutPreset
from app.pipeline.meme_stickers import (
    classify_emotion,
    classify_emotion_with_span,
    plan_meme_stickers,
)
from app.pipeline.renderer import build_filter_complex


def _make_library(root: Path) -> Path:
    for emo in ("shocked", "cool", "sad", "happy"):
        (root / emo).mkdir(parents=True)
        for i in range(3):
            im = Image.new("RGBA", (200, 220), (0, 0, 0, 0))
            for x in range(30, 170):
                for y in range(20, 200):
                    im.putpixel((x, y), (220, 150, 70, 255))
            im.save(root / emo / f"{emo}_{i}.webp")
    return root


def test_classify_emotion_and_trigger_word_span():
    assert classify_emotion("BHAI NO WAY") == "shocked"
    assert classify_emotion("lets go ace") == "cool"
    assert classify_emotion("gg we lost") == "sad"
    assert classify_emotion("the round starts") is None

    assert classify_emotion_with_span(["BHAI", "NO", "WAY!"]) == ("shocked", 1, 2)
    assert classify_emotion_with_span(["ACE", "CLUTCH", "BRO"]) == ("cool", 0, 0)
    assert classify_emotion_with_span(["This", "is", "nice,"]) == ("happy", 2, 2)


def test_plan_anchors_stickers_near_invoking_word(tmp_path):
    lib = _make_library(tmp_path / "memes")
    segs = [
        CaptionSegment(start=0.5, end=2.5, text="ace round start"),
        CaptionSegment(start=6.0, end=8.0, text="this is nice"),
    ]
    style = CaptionStyle()
    placements = plan_meme_stickers(
        segs,
        library_dir=lib,
        style=style,
        clip_duration_sec=10,
        sticker_height=132,
        min_gap_sec=1.0,
        seed=3,
    )
    assert [p.emotion for p in placements] == ["cool", "happy"]
    assert placements[0].trigger_word == "ace"
    assert placements[1].trigger_word == "nice"
    # Left-side trigger word ('ace') anchors noticeably further left than right-side ('nice')
    assert placements[0].x + 60 < placements[1].x
    text_top = 1920 - style.margin_bottom - int(round(style.font_size * 0.90))
    for p in placements:
        assert 24 <= p.x <= 1080 - 24 - p.width
        # Snugly above the caption text (within ~14px gap)
        gap = text_top - (p.y + p.height)
        assert 4 <= gap <= 16
        assert p.end > p.start


def test_fallback_sticker_when_no_keywords(tmp_path):
    lib = _make_library(tmp_path / "memes")
    segs = [CaptionSegment(start=1.0, end=3.0, text="the round starts here")]
    placements = plan_meme_stickers(
        segs, library_dir=lib, clip_duration_sec=5, event_type="clutch", seed=1
    )
    assert len(placements) == 1 and placements[0].emotion == "cool"


def test_missing_library_returns_nothing(tmp_path):
    segs = [CaptionSegment(start=0.5, end=2.5, text="no way")]
    assert plan_meme_stickers(segs, library_dir=tmp_path / "nope") == []


def test_wide_sticker_is_kept_compact(tmp_path):
    (tmp_path / "memes" / "shocked").mkdir(parents=True)
    # 2:1 wide transparent cat image
    im = Image.new("RGBA", (256, 128), (0, 0, 0, 0))
    for x in range(8, 248):
        for y in range(8, 120):
            im.putpixel((x, y), (200, 140, 80, 255))
    im.save(tmp_path / "memes" / "shocked" / "wide.webp")

    segs = [CaptionSegment(start=0.5, end=2.5, text="bhai no way")]
    pl = plan_meme_stickers(
        segs,
        library_dir=tmp_path / "memes",
        sticker_height=132,
        clip_duration_sec=5,
        prepare_dir=tmp_path / "prep",
    )
    assert len(pl) == 1
    st = pl[0]
    assert st.pre_rendered is True
    assert st.width <= 138  # compact ceiling, never oversized
    assert st.height <= 80  # preserves 2:1 aspect ratio cleanly
    assert st.x >= 24 and st.x + st.width <= 1080 - 24


def test_prepare_dir_adds_subtle_matte_outline_and_skips_box_border(tmp_path):
    lib = _make_library(tmp_path / "memes")
    segs = [CaptionSegment(start=0.5, end=2.5, text="bhai no way")]
    pl = plan_meme_stickers(
        segs,
        library_dir=lib,
        sticker_height=132,
        clip_duration_sec=5,
        prepare_dir=tmp_path / "prep",
    )
    assert len(pl) == 1
    st = pl[0]
    assert st.pre_rendered is True and st.path.exists()

    # Check PNG has transparent corners (not a solid box) and subtle matte outline pixels
    arr = np.asarray(Image.open(st.path).convert("RGBA"))
    assert arr[0, 0, 3] == 0  # transparent corner
    semi_ring = (arr[:, :, 3] > 20) & (arr[:, :, 3] < 230)
    assert int(semi_ring.sum()) > 50  # shy outline contour exists

    preset = LayoutPreset(id=1, name="t", created_at="", updated_at="")
    fc, label = build_filter_complex(
        preset, 1920, 1080, ass_filename="c.ass", meme_stickers=[(3, st)]
    )
    assert "[3:v]format=rgba," in fc
    meme_branch = fc.split("[3:v]")[1].split("[meme0]")[0]
    assert "pad=" not in meme_branch
    assert "[with_meme0]ass=" in fc and label == "vout"
