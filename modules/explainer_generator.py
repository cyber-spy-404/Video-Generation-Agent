import math
import random
import re
import subprocess
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from config import CHANNEL_NAME, FONTS_DIR
from modules.hybrid_art import hybrid_art_engine
from modules.render_utils import encode_frames_ffmpeg, get_render_fps
from modules.vox_collage_generator import (
    STOPWORDS,
    _extract_beat_headline,
    _extract_story_context,
    clamp01,
    ease_in_out,
    ease_out_back,
    ease_out_cubic,
)

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    np = None
    HAS_NUMPY = False

WIDTH = 1080
HEIGHT = 1920
FPS = get_render_fps()

# -----------------------------------------------------------------------------
# EXPLAINER STUDIO PALETTE (Cream Paper Board + Coral Italic + Highlighter)
# -----------------------------------------------------------------------------
BOARD_CREAM = (251, 247, 239)       # #FBF7EF studio desk paper
BOARD_CARD = (255, 255, 253)        # #FFFFFD rounded photo/card stock
BOARD_GRID = (224, 217, 204)        # #E0D9CC drafting dot-grid
CARD_BORDER = (212, 203, 188)       # #D4CBBC subtle archival card hairline
CARD_SHADOW = (28, 25, 23, 52)      # Layered soft studio drop shadow
INK_DARK = (24, 24, 27)             # #18181B crisp charcoal ink
INK_SOFT = (96, 92, 86)             # #605C56 secondary caption ink
CORAL_ACCENT = (232, 93, 74)        # #E85D4A signature coral italic ink
CORAL_SOFT = (253, 233, 229)        # #FDE9E5 warm coral tint
HIGHLIGHT_YELLOW = (253, 224, 71)   # #FDE047 marker highlighter swipe
TEAL_INK = (15, 118, 110)           # #0F766E slate teal diagram ink
TEAL_SOFT = (226, 244, 241)         # #E2F4F1 soft teal panel fill
TERMINAL_BG = (20, 24, 34)          # #141822 crisp dark terminal card inset
TERMINAL_MINT = (74, 222, 128)      # #4ADE80 log highlight green


# -----------------------------------------------------------------------------
# FONT LOADER (Gloock + InstrumentSerif-Italic + SpaceMono + SansBold)
# -----------------------------------------------------------------------------
@lru_cache(maxsize=16)
def load_explainer_fonts() -> Dict[str, ImageFont.FreeTypeFont]:
    def _try(candidates: List[str], size: int) -> ImageFont.FreeTypeFont:
        for fname in candidates:
            fpath = FONTS_DIR / fname
            if fpath.exists():
                try:
                    return ImageFont.truetype(str(fpath), size)
                except Exception:
                    pass
        return ImageFont.load_default()

    return {
        "serif_xl": _try(["Gloock.ttf", "SansBold.ttf"], 68),
        "serif_lg": _try(["Gloock.ttf", "SansBold.ttf"], 54),
        "serif_md": _try(["Gloock.ttf", "SansBold.ttf"], 40),
        "italic_xl": _try(["InstrumentSerif-Italic.ttf", "Gloock.ttf"], 78),
        "italic_lg": _try(["InstrumentSerif-Italic.ttf", "Gloock.ttf"], 62),
        "italic_md": _try(["InstrumentSerif-Italic.ttf", "Gloock.ttf"], 44),
        "italic_sm": _try(["InstrumentSerif-Italic.ttf", "Gloock.ttf"], 34),
        "mono_lg": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 32),
        "mono_md": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 23),
        "mono_sm": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 18),
        "sans_lg": _try(["SansBold.ttf", "ArialBlack.ttf"], 36),
        "sans_md": _try(["SansBold.ttf", "ArialBlack.ttf"], 26),
        "sans_sm": _try(["SansBold.ttf", "ArialBlack.ttf"], 20),
    }


@lru_cache(maxsize=4)
def get_base_desk_paper(seed: int = 19) -> Image.Image:
    """Pre-renders warm cream paper grain + vignette (camera grid scrolls dynamically on top)."""
    if HAS_NUMPY:
        rng = np.random.default_rng(seed)
        base = np.zeros((HEIGHT, WIDTH, 3), dtype=np.float32)
        base[:, :, 0] = BOARD_CREAM[0]
        base[:, :, 1] = BOARD_CREAM[1]
        base[:, :, 2] = BOARD_CREAM[2]
        grain = rng.normal(0.0, 2.8, (HEIGHT, WIDTH, 1)).astype(np.float32)
        yy = np.linspace(-1.0, 1.0, HEIGHT, dtype=np.float32)[:, None]
        xx = np.linspace(-1.0, 1.0, WIDTH, dtype=np.float32)[None, :]
        vig = 1.0 - 0.045 * (xx * xx + yy * yy)
        arr = np.clip((base + grain) * vig[:, :, None], 0, 255).astype(np.uint8)
        return Image.fromarray(arr, mode="RGB")
    return Image.new("RGB", (WIDTH, HEIGHT), BOARD_CREAM)


# -----------------------------------------------------------------------------
# PROGRESSIVE HAND-DRAWN ANNOTATION PRIMITIVES
# -----------------------------------------------------------------------------
def draw_hand_drawn_oval(
    draw: ImageDraw.Draw,
    box: Tuple[int, int, int, int],
    color: Tuple[int, int, int] = CORAL_ACCENT,
    progress: float = 1.0,
    width: int = 6,
    seed: int = 3,
) -> None:
    """Draws an organic slightly imperfect hand-drawn oval sweeping smoothly with `progress`."""
    p = clamp01(progress)
    if p <= 0.02:
        return
    x0, y0, x1, y1 = box
    cx = (x0 + x1) * 0.5
    cy = (y0 + y1) * 0.5
    rx = max(12.0, (x1 - x0) * 0.5)
    ry = max(10.0, (y1 - y0) * 0.5)

    steps = 44
    max_step = max(2, int(round(steps * p)))
    pts: List[Tuple[int, int]] = []
    for i in range(max_step + 1):
        frac = i / float(steps)
        ang = -math.pi * 0.55 + frac * (math.pi * 2.12)
        wobble = 1.0 + 0.045 * math.sin(ang * 3.0 + seed) + 0.025 * math.cos(ang * 5.0 - seed)
        px = int(cx + math.cos(ang) * rx * wobble)
        py = int(cy + math.sin(ang) * ry * wobble)
        pts.append((px, py))
    if len(pts) >= 2:
        draw.line(pts, fill=color, width=width, joint="curve")


def draw_hand_drawn_underline(
    draw: ImageDraw.Draw,
    x0: int,
    x1: int,
    y: int,
    color: Tuple[int, int, int] = CORAL_ACCENT,
    progress: float = 1.0,
    width: int = 5,
    double: bool = False,
) -> None:
    """Draws a crisp hand-sketched underline sweeping left-to-right."""
    p = clamp01(progress)
    if p <= 0.02 or x1 <= x0 + 6:
        return
    cur_x1 = x0 + (x1 - x0) * p
    steps = 18
    pts = []
    for i in range(steps + 1):
        frac = i / float(steps)
        px = int(x0 + (cur_x1 - x0) * frac)
        py = int(y + math.sin(frac * math.pi * 2.6) * 2.5 - frac * 2.0)
        pts.append((px, py))
    if len(pts) >= 2:
        draw.line(pts, fill=color, width=width, joint="curve")
    if double and p > 0.35:
        sub_p = clamp01((p - 0.35) / 0.65)
        sx1 = x0 + 10 + (x1 - x0 - 16) * sub_p
        pts2 = [(int(x0 + 10 + (sx1 - x0 - 10) * (i / 14.0)), int(y + 9 + math.cos(i * 0.6) * 2.0)) for i in range(15)]
        if len(pts2) >= 2:
            draw.line(pts2, fill=color, width=max(3, width - 1), joint="curve")


def draw_hand_drawn_arrow(
    draw: ImageDraw.Draw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    curve_offset: float = 48.0,
    color: Tuple[int, int, int] = INK_DARK,
    progress: float = 1.0,
    width: int = 5,
    dashed: bool = False,
) -> None:
    """Draws a progressive hand-drawn curved quadratic arrow between two points."""
    p = clamp01(progress)
    if p <= 0.02:
        return
    x0, y0 = p0
    x1, y1 = p1
    mx = (x0 + x1) * 0.5
    my = (y0 + y1) * 0.5
    dx, dy = x1 - x0, y1 - y0
    dist = max(1.0, math.hypot(dx, dy))
    nx, ny = -dy / dist, dx / dist
    cx = mx + nx * curve_offset
    cy = my + ny * curve_offset

    steps = 28
    pts: List[Tuple[int, int]] = []
    max_i = max(2, int(round(steps * p)))
    for i in range(max_i + 1):
        t = i / float(steps)
        qx = (1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t ** 2 * x1
        qy = (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t ** 2 * y1
        pts.append((int(qx), int(qy)))

    if len(pts) >= 2:
        if dashed:
            for k in range(0, len(pts) - 1, 2):
                draw.line([pts[k], pts[k + 1]], fill=color, width=width)
        else:
            draw.line(pts, fill=color, width=width, joint="curve")

    if p >= 0.85 and len(pts) >= 2:
        tx, ty = pts[-1]
        px, py = pts[-2]
        ang = math.atan2(ty - py, tx - px)
        hl = 16
        a1 = ang + math.pi * 0.80
        a2 = ang - math.pi * 0.80
        draw.line([(int(tx + math.cos(a1) * hl), int(ty + math.sin(a1) * hl)), (tx, ty)], fill=color, width=width)
        draw.line([(int(tx + math.cos(a2) * hl), int(ty + math.sin(a2) * hl)), (tx, ty)], fill=color, width=width)


def draw_highlighter_swipe(
    draw: ImageDraw.Draw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: Tuple[int, int, int] = HIGHLIGHT_YELLOW,
    progress: float = 1.0,
) -> None:
    """Draws an organic diagonal-edged marker highlighter swipe moving left-to-right."""
    p = clamp01(progress)
    if p <= 0.02 or x1 <= x0 + 4:
        return
    cur_x1 = int(x0 + (x1 - x0) * ease_out_cubic(p))
    skew = 6
    poly = [(x0 + skew, y0), (cur_x1 + skew, y0 + 2), (cur_x1 - skew, y1), (x0 - skew, y1 - 1)]
    draw.polygon(poly, fill=color)


# -----------------------------------------------------------------------------
# STORYBOARD & GLIDING BOARD COORDINATES
# -----------------------------------------------------------------------------
def _fit_phrase(text: str, max_chars: int = 44) -> str:
    """Truncates cleanly on whole-word boundaries so captions inside cards never chop mid-word."""
    words = (text or "").split()
    out: List[str] = []
    cur = 0
    for w in words:
        need = len(w) + (1 if out else 0)
        if cur + need > max_chars:
            break
        out.append(w)
        cur += need
    return " ".join(out) if out else (text or "")[:max_chars]


def _extract_cards_content(ctx: Dict[str, Any], btext: str, idx: int) -> Dict[str, Any]:
    """Pulls clean dynamic metrics & short phrases for inside a desk card."""
    metrics = ctx.get("metrics") or [("PHASE 1", 34.0), ("PEAK RATE", 78.0), ("OUTCOME", 100.0)]
    metric_label, metric_val = metrics[idx % len(metrics)]
    words = [w.strip(".,;:!?") for w in btext.split() if len(w.strip(".,;:!?")) > 0]
    snippet = _fit_phrase(" ".join(words[:11]), max_chars=44) if words else ctx.get("hero_tag", "KEY SHIFT")
    num_hits = re.findall(r"(\$?\d[\d,\.]*\s*(?:days?|floors?|%|billion|million|crore|ms|x)?)", btext, flags=re.IGNORECASE)
    callout = num_hits[0].strip() if num_hits else metric_label
    return {
        "metric_label": metric_label,
        "metric_val": metric_val,
        "snippet": snippet,
        "callout": callout.upper()[:16],
    }


def build_explainer_storyboard(
    title: str,
    script_text: str,
    duration: float,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Plans 7-10 connected Explainer board stations positioned across a continuous 2D desk canvas.
    """
    ctx = _extract_story_context(title, script_text)

    raw_sentences = [s.strip() for s in re.split(r"[.!?।]+", script_text or "") if len(s.strip()) > 3]
    if not raw_sentences:
        raw_sentences = [
            title or "How this major shift works step by step.",
            "Compare the legacy approach with the modern architecture.",
            "Targeted signals isolate bottlenecks in real time.",
            "Every layer compounds speed while cutting overhead.",
        ]

    beats_text: List[str] = []
    for sent in raw_sentences:
        words = sent.split()
        if len(words) > 13:
            clauses = [c.strip() for c in re.split(r"(?:(?<!\d),|,(?!\d)|[;—–:])+", sent) if len(c.strip().split()) >= 3]
            if len(clauses) >= 2:
                beats_text.extend(clauses)
                continue
            mid = len(words) // 2
            beats_text.append(" ".join(words[:mid]))
            beats_text.append(" ".join(words[mid:]))
        else:
            beats_text.append(sent)

    target_scenes = max(7, min(10, int(round(max(20.0, duration) / 4.0))))
    while len(beats_text) < target_scenes:
        longest_idx = max(range(len(beats_text)), key=lambda i: len(beats_text[i].split()))
        wds = beats_text[longest_idx].split()
        if len(wds) < 4:
            break
        mid = len(wds) // 2
        beats_text[longest_idx:longest_idx + 1] = [" ".join(wds[:mid]), " ".join(wds[mid:])]

    if len(beats_text) > 10:
        merged: List[str] = []
        step = len(beats_text) / 10.0
        for i in range(10):
            a = int(round(i * step))
            b = int(round((i + 1) * step))
            merged.append(" ".join(beats_text[a:b]))
        beats_text = [m for m in merged if m.strip()]

    card_cycle = [
        "stat_callout",
        "before_after",
        "flow_diagram",
        "terminal_card",
        "timeline_nodes",
        "highlight_quote",
        "stat_callout",
        "before_after",
        "flow_diagram",
        "takeaway_board",
    ]
    tilts = [-1.8, 1.6, -1.4, 2.0, -2.1, 1.4, -1.6, 1.9, -1.2, 0.8]

    total_chars = sum(max(8, len(b)) for b in beats_text)
    timeline: List[Dict[str, Any]] = []
    cur_t = 0.0
    n_beats = len(beats_text)

    # Winding serpentine desk path so camera glides diagonally down/across the paper board
    world_x = 0.0
    world_y = 0.0

    for idx, btext in enumerate(beats_text):
        if idx == n_beats - 1:
            end_t = round(duration, 3)
            scene_name = "takeaway_board"
        else:
            frac = max(8, len(btext)) / float(total_chars)
            seg_dur = max(2.8, duration * frac)
            end_t = min(round(duration - 2.6, 3), round(cur_t + seg_dur, 3))
            scene_name = card_cycle[idx % (len(card_cycle) - 1)]
            if idx == 0 and ctx.get("domain") == "cyber":
                scene_name = "terminal_card" if (job_id % 2 == 0) else "stat_callout"
            elif timeline and scene_name == timeline[-1]["scene"]:
                scene_name = card_cycle[(idx + 1) % (len(card_cycle) - 1)]

        if idx > 0:
            step_x = 980.0 if (idx % 2 == 1) else -940.0
            world_x += step_x
            world_y += 1520.0

        hl_words, accent_idx = _extract_beat_headline(btext, title)
        timeline.append({
            "index": idx,
            "start": round(cur_t, 3),
            "end": max(round(cur_t + 0.5, 3), end_t),
            "scene": scene_name,
            "text": btext,
            "headline_words": hl_words,
            "accent_idx": accent_idx,
            "world_x": world_x,
            "world_y": world_y,
            "tilt": tilts[idx % len(tilts)],
            "card_meta": _extract_cards_content(ctx, btext, idx),
        })
        cur_t = timeline[-1]["end"]

    if timeline:
        timeline[-1]["end"] = round(duration, 3)

    return timeline, ctx


# -----------------------------------------------------------------------------
# ROUNDED TILTED DESK CARD SHELL GENERATOR (CACHED)
# -----------------------------------------------------------------------------
@lru_cache(maxsize=24)
def _build_rounded_card_shell(w: int, h: int, radius: int = 28) -> Tuple[Image.Image, Image.Image]:
    """Returns `(shadow_and_plate_rgba, inner_mask_l)` for crisp tilted rounded cards."""
    pad = 36
    cw, ch = w + pad * 2, h + pad * 2
    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([pad + 6, pad + 12, pad + w + 6, pad + h + 12], radius=radius, fill=CARD_SHADOW)
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=9))

    d = ImageDraw.Draw(shadow)
    d.rounded_rectangle([pad, pad, pad + w, pad + h], radius=radius, fill=BOARD_CARD + (255,), outline=CARD_BORDER + (255,), width=2)

    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius - 2, fill=255)
    return shadow, mask


def _draw_card_content(
    beat: Dict[str, Any],
    ctx: Dict[str, Any],
    local_t: float,
    beat_dur: float,
    fonts: Dict[str, ImageFont.FreeTypeFont],
    w: int = 860,
    h: int = 660,
) -> Image.Image:
    """Renders the live animated diagram/data inside a rounded desk card."""
    inner = Image.new("RGB", (w, h), BOARD_CARD)
    d = ImageDraw.Draw(inner)
    p = clamp01(local_t / max(0.5, beat_dur))
    draw_p = clamp01(local_t / 1.15)  # Hand-drawn elements finish drawing cleanly in first ~1.15s
    scene = beat.get("scene", "stat_callout")
    meta = beat.get("card_meta", {})
    idx = beat.get("index", 0)

    # Top card header strip inside rounded plate
    d.rectangle([0, 0, w, 66], fill=(246, 241, 231))
    d.line([(0, 66), (w, 66)], fill=CARD_BORDER, width=2)
    d.rounded_rectangle([24, 15, 86, 51], radius=12, fill=CORAL_ACCENT)
    d.text((38, 22), f"{idx + 1:02d}", fill=BOARD_CARD, font=fonts["mono_md"])
    tag = ctx.get("hero_tag", "EXPLAINER")[:18]
    d.text((104, 22), f"CARD // {tag}", fill=INK_DARK, font=fonts["mono_md"])
    d.text((w - 200, 22), scene.replace("_", " ").upper()[:15], fill=INK_SOFT, font=fonts["mono_sm"])

    # Faint inner dot grid inside card
    for gx in range(42, w - 30, 44):
        for gy in range(96, h - 30, 44):
            d.point((gx, gy), fill=(230, 224, 214))

    if scene == "stat_callout":
        hero_num = meta.get("callout", "100%")
        sub_lbl = meta.get("metric_label", "KEY SIGNAL")
        snip = meta.get("snippet", "")

        # Highlighter swipe across sub-label
        draw_highlighter_swipe(d, 56, 114, 340, 148, HIGHLIGHT_YELLOW, progress=draw_p * 1.4)
        d.text((64, 118), sub_lbl, fill=INK_DARK, font=fonts["mono_md"])

        # Big central stat
        tw = int(d.textlength(hero_num, font=fonts["serif_xl"]))
        tx = max(60, (w - tw) // 2)
        ty = 210
        d.text((tx, ty), hero_num, fill=INK_DARK, font=fonts["serif_xl"])

        # Progressive hand-drawn Coral oval around the big number!
        draw_hand_drawn_oval(
            d,
            (tx - 34, ty - 22, tx + tw + 34, ty + 96),
            color=CORAL_ACCENT,
            progress=clamp01((draw_p - 0.15) * 1.4),
            width=6,
            seed=idx + 5,
        )

        # Comparison metrics bar row at bottom
        metrics = ctx.get("metrics") or [("SPEED", 85.0), ("COST", 25.0), ("IMPACT", 95.0)]
        max_v = max(1.0, max(v for _, v in metrics[:3]))
        bx = 70
        by = 395
        for m_i, (mlbl, mval) in enumerate(metrics[:3]):
            fill_col = CORAL_ACCENT if m_i == 0 else TEAL_INK
            d.text((bx, by + m_i * 72), mlbl[:14], fill=INK_DARK, font=fonts["mono_sm"])
            d.rounded_rectangle([240, by + m_i * 72 - 2, w - 70, by + m_i * 72 + 28], radius=8, fill=(238, 232, 220))
            bar_span = int((w - 310) * (mval / max_v) * ease_out_cubic(clamp01(p * 2.2 - m_i * 0.15)))
            if bar_span > 8:
                d.rounded_rectangle([240, by + m_i * 72 - 2, 240 + bar_span, by + m_i * 72 + 28], radius=8, fill=fill_col)

        d.text((64, h - 56), snip[:52], fill=INK_SOFT, font=fonts["sans_sm"])

    elif scene == "before_after":
        # Left "BEFORE" slate card vs Right "AFTER" coral highlighted card + animated arrow
        d.rounded_rectangle([46, 120, 386, 510], radius=20, fill=(242, 238, 230), outline=CARD_BORDER, width=2)
        d.text((76, 148), "BEFORE", fill=INK_SOFT, font=fonts["mono_lg"])
        d.line([(74, 198), (350, 198)], fill=CARD_BORDER, width=2)
        d.text((76, 224), ctx.get("origin_label", "LEGACY WAY")[:18], fill=INK_DARK, font=fonts["sans_md"])
        # Strikethrough lines representing slow/fragile legacy method
        for k in range(3):
            yy = 290 + k * 54
            d.rounded_rectangle([76, yy, 320 - k * 24, yy + 22], radius=6, fill=(214, 208, 198))
        if draw_p > 0.25:
            sp = clamp01((draw_p - 0.25) * 1.6)
            d.line([(72, 435), (int(72 + 260 * sp), 275)], fill=(180, 65, 55), width=5)

        # Animated arrow bridging Before -> After
        draw_hand_drawn_arrow(d, (394, 315), (466, 315), curve_offset=-26.0, color=CORAL_ACCENT, progress=draw_p * 1.4, width=6)

        d.rounded_rectangle([474, 120, w - 46, 510], radius=20, fill=CORAL_SOFT, outline=CORAL_ACCENT, width=3)
        draw_highlighter_swipe(d, 498, 144, 650, 184, HIGHLIGHT_YELLOW, progress=draw_p * 1.3)
        d.text((504, 148), "AFTER", fill=CORAL_ACCENT, font=fonts["mono_lg"])
        d.line([(502, 198), (w - 74, 198)], fill=(235, 185, 175), width=2)
        d.text((504, 224), ctx.get("dest_label", "NEW METHOD")[:18], fill=INK_DARK, font=fonts["sans_md"])
        right_callout = meta.get("callout", "SHIFT")[:14]
        right_font = fonts["italic_md"] if d.textlength(right_callout, font=fonts["italic_lg"]) > 280 else fonts["italic_lg"]
        d.text((504, 286), right_callout, fill=CORAL_ACCENT, font=right_font)
        draw_hand_drawn_underline(d, 504, 710, 366, CORAL_ACCENT, progress=clamp01((draw_p - 0.3) * 1.6), width=5, double=True)
        d.text((504, 405), meta.get("metric_label", "EFFICIENCY GAIN")[:18], fill=INK_DARK, font=fonts["mono_sm"])

        d.text((54, h - 72), meta.get("snippet", "")[:54], fill=INK_SOFT, font=fonts["sans_sm"])

    elif scene == "flow_diagram":
        nodes = [
            (72, 230, "01 // TRIGGER", ctx.get("origin_label", "INPUT SOURCE")[:16], TEAL_SOFT, TEAL_INK),
            (318, 390, "02 // MECHANISM", meta.get("metric_label", "CORE ENGINE")[:16], HIGHLIGHT_YELLOW, INK_DARK),
            (562, 230, "03 // IMPACT", ctx.get("dest_label", "RESULT TARGET")[:16], CORAL_SOFT, CORAL_ACCENT),
        ]
        draw_hand_drawn_arrow(d, (275, 290), (355, 395), curve_offset=-36.0, color=INK_DARK, progress=clamp01(draw_p * 1.6), width=5)
        draw_hand_drawn_arrow(d, (520, 415), (600, 310), curve_offset=-36.0, color=CORAL_ACCENT, progress=clamp01((draw_p - 0.25) * 1.6), width=5)

        active_node = int(p * 3.0) % 3
        for n_i, (nx, ny, nl, nt, nbg, nfg) in enumerate(nodes):
            bw, bh = 232, 134
            border_w = 4 if n_i == active_node else 2
            d.rounded_rectangle([nx, ny, nx + bw, ny + bh], radius=18, fill=nbg, outline=nfg, width=border_w)
            d.text((nx + 18, ny + 22), nl, fill=nfg, font=fonts["mono_sm"])
            d.text((nx + 18, ny + 62), nt, fill=INK_DARK, font=fonts["sans_sm"])

        draw_highlighter_swipe(d, 64, 558, 430, 594, HIGHLIGHT_YELLOW, progress=draw_p)
        d.text((70, 562), meta.get("snippet", "")[:48], fill=INK_DARK, font=fonts["sans_sm"])

    elif scene == "terminal_card":
        # Dark Studio Code Card pinned inside rounded frame
        d.rounded_rectangle([46, 108, w - 46, 540], radius=22, fill=TERMINAL_BG)
        # Window dots
        for ci, ccol in enumerate([(239, 68, 68), (245, 158, 11), (34, 197, 94)]):
            d.ellipse([74 + ci * 26, 132, 90 + ci * 26, 148], fill=ccol)
        d.text((170, 128), f"{ctx.get('domain', 'system').upper()}_TRACE.LOG", fill=(156, 163, 175), font=fonts["mono_sm"])

        lines = [
            (f"$ trace --topic \"{ctx.get('hero_tag', 'EXPLAINER')[:20]}\"", (203, 213, 225)),
            (f"[+] origin : {ctx.get('origin_label', 'SOURCE')}", (148, 163, 184)),
            (f"[+] signal : {meta.get('callout', 'VERIFIED')}", HIGHLIGHT_YELLOW),
            (f"[!] delta  : {meta.get('metric_label', 'BENCHMARK')}", (248, 113, 113)),
            (f"[✓] status : EXECUTING CLEAN CHAIN", TERMINAL_MINT),
        ]
        revealed_lines = max(1, min(len(lines), int(p * (len(lines) + 1.4))))
        for li, (ltxt, lcol) in enumerate(lines[:revealed_lines]):
            d.text((74, 186 + li * 62), ltxt[:44], fill=lcol, font=fonts["mono_md"])

        draw_hand_drawn_underline(d, 74, w - 90, 588, CORAL_ACCENT, progress=draw_p, width=5)
        d.text((74, 556), meta.get("snippet", "")[:50], fill=INK_DARK, font=fonts["sans_sm"])

    elif scene == "timeline_nodes":
        d.text((58, 106), "PROGRESSION & MILESTONES", fill=INK_SOFT, font=fonts["mono_md"])
        pts = [(110, 455), (290, 385), (490, 290), (725, 185)]
        # Faint guide anchors visible before stroke arrives
        for px, py in pts:
            d.ellipse([px - 12, py - 12, px + 12, py + 12], fill=(240, 234, 224), outline=(212, 204, 192), width=2)

        total_segs = len(pts) - 1
        prog_seg = clamp01(draw_p * 1.15) * total_segs
        for si in range(total_segs):
            seg_p = clamp01(prog_seg - si)
            if seg_p > 0.0:
                x0, y0 = pts[si]
                x1, y1 = pts[si + 1]
                cx = int(x0 + (x1 - x0) * seg_p)
                cy = int(y0 + (y1 - y0) * seg_p)
                d.line([(x0, y0), (cx, cy)], fill=CORAL_ACCENT, width=7)

        for ni, (px, py) in enumerate(pts):
            if prog_seg + 0.1 >= ni:
                r = 16 if ni == len(pts) - 1 else 12
                col = CORAL_ACCENT if ni == len(pts) - 1 else TEAL_INK
                d.ellipse([px - r, py - r, px + r, py + r], fill=col, outline=BOARD_CARD, width=3)
                d.text((px - 36, py + 24), f"STEP {ni + 1}", fill=INK_DARK, font=fonts["mono_sm"])

        draw_hand_drawn_oval(d, (665, 138, 785, 232), color=CORAL_ACCENT, progress=clamp01((draw_p - 0.65) * 2.8), width=5)
        d.text((58, 548), meta.get("snippet", "")[:50], fill=INK_DARK, font=fonts["sans_md"])

    elif scene == "highlight_quote":
        d.text((64, 118), "KEY INSIGHT", fill=CORAL_ACCENT, font=fonts["mono_md"])
        words = (beat.get("text") or meta.get("snippet") or "").split()[:9]
        accent_w = words[beat.get("accent_idx", 0) % len(words)] if words else ""
        # Wrap big editorial pull-quote with highlighter swipe behind focal word
        lines: List[List[str]] = [[]]
        cw = 0
        for w_tok in words:
            if cw + len(w_tok) + 1 > 19 and len(lines) < 3 and lines[-1]:
                lines.append([w_tok])
                cw = len(w_tok)
            else:
                lines[-1].append(w_tok)
                cw += len(w_tok) + 1

        qy = 200
        for line in lines:
            qx = 64
            for w_tok in line:
                is_em = (w_tok == accent_w)
                fnt = fonts["italic_xl"] if is_em else fonts["serif_lg"]
                col = CORAL_ACCENT if is_em else INK_DARK
                ww = int(d.textlength(w_tok, font=fnt))
                if is_em:
                    draw_highlighter_swipe(d, qx - 6, qy + 12, qx + ww + 10, qy + 66, HIGHLIGHT_YELLOW, progress=draw_p)
                d.text((qx, qy), w_tok, fill=col, font=fnt)
                qx += int(d.textlength(w_tok + " ", font=fnt))
            qy += 92

        draw_hand_drawn_underline(d, 64, 480, 560, CORAL_ACCENT, progress=draw_p, width=5, double=True)

    else:  # takeaway_board
        draw_highlighter_swipe(d, 58, 118, 420, 166, HIGHLIGHT_YELLOW, progress=draw_p * 1.4)
        d.text((66, 124), "FINAL TAKEAWAY", fill=INK_DARK, font=fonts["mono_lg"])
        hero_tag = ctx.get("hero_tag", "VERIFIED BREAKDOWN")
        tag_font = fonts["italic_lg"] if d.textlength(hero_tag, font=fonts["italic_xl"]) > (w - 132) else fonts["italic_xl"]
        d.text((66, 200), hero_tag, fill=CORAL_ACCENT, font=tag_font)
        metrics = ctx.get("metrics") or [("KEY SHIFT", 100.0)]
        for mi, (mlbl, _) in enumerate(metrics[:3]):
            yy = 315 + mi * 76
            d.rounded_rectangle([66, yy, w - 66, yy + 56], radius=14, fill=(246, 241, 231), outline=CARD_BORDER, width=2)
            d.ellipse([86, yy + 15, 112, yy + 41], fill=CORAL_ACCENT)
            d.text((132, yy + 14), mlbl, fill=INK_DARK, font=fonts["mono_md"])
        draw_hand_drawn_underline(d, 66, 360, 576, CORAL_ACCENT, progress=draw_p, width=5)
        d.text((66, 540), f"FOLLOW @{(CHANNEL_NAME or 'THE SPY').upper()} FOR DAILY BREAKDOWNS", fill=INK_SOFT, font=fonts["mono_sm"])

    return inner


def _paste_tilted_rounded_card(
    canvas: Image.Image,
    inner_img: Image.Image,
    center_xy: Tuple[float, float],
    angle: float,
    scale: float = 1.0,
) -> None:
    """Composites `inner_img` cleanly inside a pre-cached rounded shadow frame at `(cx, cy)`."""
    w, h = inner_img.size
    shell, mask = _build_rounded_card_shell(w, h, 28)
    pad = 36

    card = shell.copy()
    card.paste(inner_img, (pad, pad), mask)

    if abs(scale - 1.0) > 0.02:
        nw = max(40, int(card.width * scale))
        nh = max(40, int(card.height * scale))
        card = card.resize((nw, nh), Image.BILINEAR)
    if abs(angle) > 0.05:
        card = card.rotate(angle, expand=True, resample=Image.BILINEAR)

    cx, cy = center_xy
    dest_x = int(cx - card.width * 0.5)
    dest_y = int(cy - card.height * 0.5)
    # Skip offscreen cards completely
    if dest_x > WIDTH + 40 or dest_y > HEIGHT + 40 or dest_x + card.width < -40 or dest_y + card.height < -40:
        return
    canvas.paste(card, (dest_x, dest_y), card)


# -----------------------------------------------------------------------------
# HEADER, WORD-BY-WORD KINETIC CORAL-ITALIC HEADLINE & FOLIO
# -----------------------------------------------------------------------------
def draw_explainer_masthead(
    draw: ImageDraw.Draw,
    beat_idx: int,
    total_beats: int,
    t: float,
    duration: float,
    ctx: Dict[str, Any],
    fonts: Dict[str, ImageFont.FreeTypeFont],
) -> None:
    brand = (CHANNEL_NAME or "THE SPY").upper()
    draw.line([(54, 44), (WIDTH - 54, 44)], fill=CARD_BORDER, width=2)
    draw.line([(54, 114), (WIDTH - 54, 114)], fill=CARD_BORDER, width=2)

    draw.rounded_rectangle([54, 56, 396, 102], radius=10, fill=INK_DARK)
    draw.text((70, 66), f"{brand} // EXPLAINER", fill=BOARD_CREAM, font=fonts["mono_sm"])

    tag = ctx.get("hero_tag", "EXPLAINER BOARD")[:18]
    draw.text((420, 66), tag, fill=CORAL_ACCENT, font=fonts["mono_sm"])

    draw.text((WIDTH - 220, 66), f"CARD {beat_idx + 1:02d}/{total_beats:02d}", fill=INK_DARK, font=fonts["mono_sm"])

    prog = clamp01(t / max(0.5, duration))
    bar_w = int((WIDTH - 108) * prog)
    draw.line([(54, 118), (54 + bar_w, 118)], fill=CORAL_ACCENT, width=5)

    draw.line([(54, HEIGHT - 84), (WIDTH - 54, HEIGHT - 84)], fill=CARD_BORDER, width=1)
    draw.text((54, HEIGHT - 68), "EXPLAINER PAPER BOARD EDITION", fill=INK_SOFT, font=fonts["mono_sm"])
    draw.text((WIDTH - 210, HEIGHT - 68), f"T+{t:04.1f}S", fill=INK_SOFT, font=fonts["mono_sm"])


def draw_explainer_headline(
    draw: ImageDraw.Draw,
    words: List[str],
    accent_idx: int,
    local_p: float,
    fonts: Dict[str, ImageFont.FreeTypeFont],
) -> None:
    """
    Word-by-word upward slide kinetic headline with Coral Italic emphasis words & yellow highlighter swipe.
    """
    max_w = WIDTH - 140
    lines: List[List[Tuple[str, bool, int]]] = [[]]
    line_widths: List[int] = [0]

    for i, w in enumerate(words):
        is_coral = (i == accent_idx)
        fnt = fonts["italic_xl"] if is_coral else fonts["serif_xl"]
        ww = draw.textlength(w + " ", font=fnt)
        if line_widths[-1] + ww > max_w and len(lines) < 2 and lines[-1]:
            lines.append([(w, is_coral, i)])
            line_widths.append(int(ww))
        else:
            lines[-1].append((w, is_coral, i))
            line_widths[-1] += int(ww)

    y = 148 if len(lines) == 2 else 182
    n_words = max(1, len(words))

    for line in lines:
        total_w = int(sum(
            draw.textlength(w + " ", font=(fonts["italic_xl"] if is_coral else fonts["serif_xl"]))
            for w, is_coral, _ in line
        ))
        x = (WIDTH - total_w) // 2
        for w, is_coral, w_idx in line:
            fnt = fonts["italic_xl"] if is_coral else fonts["serif_xl"]
            col = CORAL_ACCENT if is_coral else INK_DARK
            # Stagger each word's upward reveal cleanly across opening 0.55 of the beat
            start_f = (w_idx / float(n_words)) * 0.40
            wp = clamp01((local_p - start_f) / 0.24)
            slide_y = int((1.0 - ease_out_back(wp)) * 22)
            w_len = int(draw.textlength(w, font=fnt))
            if is_coral and wp > 0.15:
                draw_highlighter_swipe(
                    draw, x - 6, y + slide_y + 18, x + w_len + 8, y + slide_y + 68,
                    HIGHLIGHT_YELLOW, progress=(wp - 0.15) / 0.85,
                )
            draw.text((x, y + slide_y), w, fill=col, font=fnt)
            x += int(draw.textlength(w + " ", font=fnt))
        y += 88


# -----------------------------------------------------------------------------
# CONTINUOUS CAMERA FRAME RENDERER & PUBLIC ENTRYPOINT
# -----------------------------------------------------------------------------
def render_explainer_frame(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
    suppress_first_headline: bool = True,
) -> Image.Image:
    """Renders a single 1080x1920 frame by gliding the camera smoothly over the paper board."""
    fonts = load_explainer_fonts()
    active_idx = len(timeline) - 1
    for i, b in enumerate(timeline):
        if b["start"] <= t < b["end"]:
            active_idx = i
            break

    active_beat = timeline[active_idx]
    beat_dur = max(0.5, active_beat["end"] - active_beat["start"])
    local_t = max(0.0, t - active_beat["start"])
    local_p = clamp01(local_t / beat_dur)

    # Smooth camera glide from previous station onto active station during opening 0.45s of beat
    glide_dur = 0.45
    if active_idx > 0 and local_t < glide_dur:
        prev_beat = timeline[active_idx - 1]
        gp = ease_in_out(local_t / glide_dur)
        cam_x = prev_beat["world_x"] + (active_beat["world_x"] - prev_beat["world_x"]) * gp
        cam_y = prev_beat["world_y"] + (active_beat["world_y"] - prev_beat["world_y"]) * gp
    else:
        # Subtle living desk float while dwelling on a card
        cam_x = active_beat["world_x"] + math.sin(local_p * math.pi) * 14.0
        cam_y = active_beat["world_y"] + math.cos(local_p * math.pi * 0.5) * 10.0

    # Fast scrolling drafting dot-grid so camera panning feels physical & continuous at 30 FPS
    spacing = 54
    off_x = (-int(cam_x)) % spacing
    off_y = (-int(cam_y)) % spacing
    if HAS_NUMPY:
        arr = np.array(get_base_desk_paper(), copy=True)
        arr[off_y::spacing, off_x::spacing] = BOARD_GRID
        img = Image.fromarray(arr, mode="RGB")
        d = ImageDraw.Draw(img)
    else:
        img = get_base_desk_paper().copy()
        d = ImageDraw.Draw(img)
        for gx in range(off_x, WIDTH, spacing):
            for gy in range(off_y, HEIGHT, spacing):
                d.point((gx, gy), fill=BOARD_GRID)

    center_screen_x = WIDTH * 0.5
    center_screen_y = 835.0

    # Draw continuous hand-drawn dashed ink curves linking stations across the board
    for k in range(max(0, active_idx - 1), min(len(timeline) - 1, active_idx + 1)):
        b0 = timeline[k]
        b1 = timeline[k + 1]
        p0 = (center_screen_x + b0["world_x"] - cam_x, center_screen_y + b0["world_y"] - cam_y + 180)
        p1 = (center_screen_x + b1["world_x"] - cam_x, center_screen_y + b1["world_y"] - cam_y - 180)
        draw_hand_drawn_arrow(d, p0, p1, curve_offset=85.0, color=CORAL_ACCENT, progress=1.0, width=5, dashed=True)

    # Composite visible tilted cards (previous/next drift naturally off/onto frame)
    for k in range(max(0, active_idx - 1), min(len(timeline), active_idx + 2)):
        b = timeline[k]
        sx = center_screen_x + (b["world_x"] - cam_x)
        sy = center_screen_y + (b["world_y"] - cam_y)
        is_current = (k == active_idx)
        bt = local_t if is_current else (0.2 if k > active_idx else 1.5)
        bd = beat_dur if is_current else max(0.5, b["end"] - b["start"])
        card_scale = (0.98 + 0.02 * ease_out_cubic(min(1.0, local_t / 0.5))) if is_current else 0.94
        card_inner = _draw_card_content(b, ctx, bt, bd, fonts)
        _paste_tilted_rounded_card(img, card_inner, (sx, sy), angle=b.get("tilt", 0.0), scale=card_scale)

    d = ImageDraw.Draw(img)
    # Clean header/footer paper backing so mid-transition cards glide smoothly underneath chrome
    d.rectangle([0, 0, WIDTH, 122], fill=BOARD_CREAM)
    d.rectangle([0, HEIGHT - 90, WIDTH, HEIGHT], fill=BOARD_CREAM)
    draw_explainer_masthead(d, active_beat["index"], len(timeline), t, duration, ctx, fonts)
    headline_ready = (active_beat["index"] == 0) or (local_t >= 0.30)
    if headline_ready and not (suppress_first_headline and active_beat["index"] == 0 and t < 3.6):
        hl_p = clamp01((local_t - (0.30 if active_beat["index"] > 0 else 0.0)) / max(0.5, beat_dur - 0.30))
        draw_explainer_headline(d, active_beat["headline_words"], active_beat["accent_idx"], hl_p, fonts)

    return img


def render_scene_frame_safe(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
) -> Image.Image:
    return render_explainer_frame(t, duration, timeline, ctx, suppress_first_headline=True)


def generate_explainer_video(
    duration: float,
    output_path: str,
    ffmpeg_bin: str,
    title: str = "",
    script_text: Optional[str] = None,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> List[Dict[str, Any]]:
    """Renders a complete 9:16 Explainer paper-board video track via rawvideo -> FFmpeg."""
    timeline, ctx = build_explainer_storyboard(
        title=title,
        script_text=script_text or "",
        duration=duration,
        word_timings=word_timings,
        job_id=job_id,
    )
    ctx["hero_plate"] = hybrid_art_engine.generate_hero_plate(title or ctx.get("hero_tag", ""), visual_style="explainer")
    fps = get_render_fps()
    encode_frames_ffmpeg(
        duration=duration,
        fps=fps,
        render_fn=lambda ts: render_scene_frame_safe(ts, duration, timeline, ctx),
        output_path=output_path,
        ffmpeg_bin=ffmpeg_bin,
    )
    return timeline
