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

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    np = None
    HAS_NUMPY = False

# 9:16 Vertical Canvas
WIDTH = 1080
HEIGHT = 1920
FPS = get_render_fps()

# -----------------------------------------------------------------------------
# 1960s VOX COLLAGE COLOR PALETTE
# -----------------------------------------------------------------------------
CREAM_PAPER = (242, 236, 224)       # #F2ECE0 warm archival stock
PAPER_ALT = (233, 224, 207)         # #E9E0CF aged newsprint
TORN_WHITE = (252, 250, 245)        # #FCFAF5 torn magazine cutout border
POWDER_BLUE = (174, 208, 230)       # #AED0E6 signature 1960s powder-blue sky
POWDER_BLUE_DEEP = (138, 184, 214)  # #8AB8D6 horizon blue
VOX_BLUE = (29, 95, 214)            # #1D5FD6 signature cobalt blue accent word
INK_BLACK = (24, 24, 27)            # #18181B primary editorial ink
INK_MUTED = (88, 86, 82)            # #585652 archival gray ink
STAMP_RED = (196, 54, 44)           # #C4362C vintage editorial stamp red
MUSTARD_YELLOW = (232, 184, 62)     # #E8B83E 1960s magazine ochre
SAGE_TEAL = (62, 134, 128)          # #3E8680 mid-century teal
TAPE_RGBA = (229, 215, 178, 195)    # Translucent masking tape
SHADOW_RGBA = (26, 24, 22, 58)      # Soft paper drop shadow

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of",
    "with", "by", "from", "up", "about", "into", "over", "after", "is", "are",
    "was", "were", "be", "been", "being", "have", "has", "had", "do", "does",
    "did", "will", "would", "could", "should", "may", "might", "that", "this",
    "these", "those", "it", "its", "they", "them", "their", "you", "your",
    "we", "our", "he", "she", "how", "why", "what", "when", "where", "who",
    "which", "just", "here", "there", "than", "then", "also", "very", "more",
    "yeh", "woh", "hai", "hain", "tha", "the", "ki", "ka", "ke", "ko", "mein",
    "par", "se", "aur", "bhi", "ek", "hum", "aap", "tum", "ne", "jab", "toh",
    "sirf", "kisi", "bina", "nahi", "kar", "rahe", "raha", "gaya", "hui",
}


def clamp01(val: float) -> float:
    return max(0.0, min(1.0, float(val)))


def ease_out_cubic(t: float) -> float:
    p = clamp01(t)
    return 1.0 - (1.0 - p) ** 3


def ease_out_back(t: float) -> float:
    p = clamp01(t)
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((p - 1.0) ** 3) + c1 * ((p - 1.0) ** 2)


def ease_in_out(t: float) -> float:
    p = clamp01(t)
    return p * p * (3.0 - 2.0 * p)


# -----------------------------------------------------------------------------
# FONT LOADER (Gloock Editorial Serif + Space Mono + Sans Bold)
# -----------------------------------------------------------------------------
@lru_cache(maxsize=16)
def load_vox_fonts() -> Dict[str, ImageFont.FreeTypeFont]:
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
        "serif_xl": _try(["Gloock.ttf", "SansBold.ttf", "Impact.ttf"], 72),
        "serif_lg": _try(["Gloock.ttf", "SansBold.ttf", "Impact.ttf"], 58),
        "serif_md": _try(["Gloock.ttf", "SansBold.ttf", "Impact.ttf"], 42),
        "serif_sm": _try(["Gloock.ttf", "SansBold.ttf", "Impact.ttf"], 30),
        "mono_lg": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 34),
        "mono_md": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 24),
        "mono_sm": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 19),
        "sans_lg": _try(["SansBold.ttf", "ArialBlack.ttf"], 36),
        "sans_md": _try(["SansBold.ttf", "ArialBlack.ttf"], 26),
        "sans_sm": _try(["SansBold.ttf", "ArialBlack.ttf"], 21),
    }


# -----------------------------------------------------------------------------
# TACTILE PAPER TEXTURE & TORN-BORDER CUTOUT HELPERS
# -----------------------------------------------------------------------------
@lru_cache(maxsize=12)
def get_paper_background(seed: int = 7) -> Image.Image:
    """Builds and caches a 1080x1920 warm 1960s archival paper texture canvas."""
    if HAS_NUMPY:
        rng = np.random.default_rng(seed)
        base = np.zeros((HEIGHT, WIDTH, 3), dtype=np.float32)
        base[:, :, 0] = CREAM_PAPER[0]
        base[:, :, 1] = CREAM_PAPER[1]
        base[:, :, 2] = CREAM_PAPER[2]

        # Fine grain + subtle low-frequency paper tooth
        grain = rng.normal(0.0, 4.2, (HEIGHT, WIDTH, 1)).astype(np.float32)
        low_grain = rng.normal(0.0, 3.0, (HEIGHT // 8, WIDTH // 8, 1)).astype(np.float32)
        low_up = np.repeat(np.repeat(low_grain, 8, axis=0), 8, axis=1)[:HEIGHT, :WIDTH]

        # Gentle archival edge vignette
        yy = np.linspace(-1.0, 1.0, HEIGHT, dtype=np.float32)[:, None]
        xx = np.linspace(-1.0, 1.0, WIDTH, dtype=np.float32)[None, :]
        vig = 1.0 - 0.055 * (xx * xx + yy * yy)

        arr = np.clip((base + grain + low_up) * vig[:, :, None], 0, 255).astype(np.uint8)
        img = Image.fromarray(arr, mode="RGB")
    else:
        img = Image.new("RGB", (WIDTH, HEIGHT), CREAM_PAPER)
        rng_py = random.Random(seed)
        d = ImageDraw.Draw(img)
        for _ in range(3200):
            x = rng_py.randint(0, WIDTH - 1)
            y = rng_py.randint(0, HEIGHT - 1)
            delta = rng_py.randint(-8, 8)
            col = tuple(max(0, min(255, c + delta)) for c in CREAM_PAPER)
            d.point((x, y), fill=col)

    d = ImageDraw.Draw(img)
    # Faint archival graph grid dots across canvas
    dot_col = (216, 208, 194)
    for gx in range(54, WIDTH - 30, 54):
        for gy in range(144, HEIGHT - 120, 54):
            d.point((gx, gy), fill=dot_col)

    # Subtle paper fiber flecks
    rng_f = random.Random(seed + 99)
    for _ in range(140):
        fx = rng_f.randint(20, WIDTH - 20)
        fy = rng_f.randint(20, HEIGHT - 20)
        fl = rng_f.randint(6, 22)
        ang = rng_f.uniform(0, math.pi)
        ex = int(fx + math.cos(ang) * fl)
        ey = int(fy + math.sin(ang) * fl)
        d.line([(fx, fy), (ex, ey)], fill=(224, 215, 198), width=1)

    return img


def build_torn_polygon(x0: int, y0: int, x1: int, y1: int, seed: int = 1, jag: int = 7, step: int = 16) -> List[Tuple[int, int]]:
    """Generates an organic jagged torn-paper polygon around a rectangle."""
    rng = random.Random(seed)
    pts: List[Tuple[int, int]] = []
    for x in range(x0, x1, step):
        pts.append((x, y0 + rng.randint(-jag, jag)))
    for y in range(y0, y1, step):
        pts.append((x1 + rng.randint(-jag, jag), y))
    for x in range(x1, x0, -step):
        pts.append((x, y1 + rng.randint(-jag, jag)))
    for y in range(y1, y0, -step):
        pts.append((x0 + rng.randint(-jag, jag), y))
    return pts


@lru_cache(maxsize=24)
def _get_torn_card_shell(
    iw: int,
    ih: int,
    border_px: int,
    add_tape: bool,
    seed: int,
    paper_color: Tuple[int, int, int],
) -> Tuple[Image.Image, Image.Image, int]:
    """Pre-bakes and caches the torn white paper frame, soft drop shadow, and masking tape."""
    pad = border_px + 28
    cw = iw + pad * 2
    ch = ih + pad * 2

    x0, y0 = pad - border_px, pad - border_px
    x1, y1 = pad + iw + border_px, pad + ih + border_px
    outer_poly = build_torn_polygon(x0, y0, x1, y1, seed=seed, jag=6, step=14)

    shadow_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sd.polygon([(px + 8, py + 11) for px, py in outer_poly], fill=SHADOW_RGBA)
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=6))

    d = ImageDraw.Draw(shadow_layer)
    d.polygon(outer_poly, fill=paper_color + (255,), outline=(210, 202, 188, 255))

    tape_overlay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    if add_tape:
        tape_w, tape_h = 84, 24
        tape_top = Image.new("RGBA", (tape_w, tape_h), TAPE_RGBA)
        td = ImageDraw.Draw(tape_top)
        td.line([(0, 0), (tape_w, 0)], fill=(248, 242, 224, 170), width=1)
        tape_l = tape_top.rotate(28, expand=True, resample=Image.BILINEAR)
        tape_r = tape_top.rotate(-24, expand=True, resample=Image.BILINEAR)
        tape_overlay.alpha_composite(tape_l, (max(4, x0 - 10), max(2, y0 - 12)))
        tape_overlay.alpha_composite(tape_r, (min(cw - tape_r.width - 4, x1 - tape_r.width + 14), max(2, y0 - 10)))

    return shadow_layer, tape_overlay, pad


def paste_torn_cutout(
    canvas: Image.Image,
    inner_img: Image.Image,
    dest_xy: Tuple[int, int],
    border_px: int = 18,
    angle: float = 0.0,
    add_tape: bool = True,
    seed: int = 1,
    paper_color: Tuple[int, int, int] = TORN_WHITE,
) -> None:
    """
    Wraps `inner_img` inside an organic torn white paper border with cached drop shadow,
    optional slight tilt, and translucent masking tape strips, composited onto `canvas`.
    """
    iw, ih = inner_img.size
    shell_bg, tape_overlay, pad = _get_torn_card_shell(iw, ih, border_px, add_tape, seed, paper_color)

    card = shell_bg.copy()
    card.paste(inner_img, (pad, pad))
    if add_tape:
        card.paste(tape_overlay, (0, 0), tape_overlay)

    if abs(angle) > 0.05:
        card = card.rotate(angle, expand=True, resample=Image.BILINEAR)

    dx, dy = dest_xy
    canvas.paste(card, (int(dx - pad), int(dy - pad)), card)


def draw_halftone_overlay(draw: ImageDraw.Draw, box: Tuple[int, int, int, int], dot_color: Tuple[int, int, int], spacing: int = 16, radius: int = 2) -> None:
    """Adds subtle 1960s newsprint halftone dots across a plate."""
    x0, y0, x1, y1 = box
    for row_i, y in enumerate(range(y0 + 6, y1 - 4, spacing)):
        offset = (spacing // 2) if (row_i % 2 == 1) else 0
        for x in range(x0 + 6 + offset, x1 - 4, spacing):
            draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=dot_color)


# -----------------------------------------------------------------------------
# STORYBOARD & BLUE-WORD EXTRACTOR (ADAPTS TO ANY STORY/SCRIPT)
# -----------------------------------------------------------------------------
def _pick_blue_accent_word(words: List[str]) -> int:
    """Selects the single best keyword index for Vox's signature blue accent word."""
    if not words:
        return 0
    best_idx = 0
    best_score = -1
    for i, raw in enumerate(words):
        clean = re.sub(r"[^A-Za-z0-9%$]", "", raw)
        low = clean.lower()
        score = 0
        if any(ch.isdigit() for ch in clean):
            score += 40
        if clean.isupper() and len(clean) >= 2:
            score += 18
        if low not in STOPWORDS and len(clean) >= 4:
            score += 15 + min(12, len(clean))
        elif low not in STOPWORDS:
            score += 5
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx


def _extract_beat_headline(text: str, fallback_title: str) -> Tuple[List[str], int]:
    """Produces a crisp 3-5 word editorial headline and index of the blue accent word."""
    cleaned = re.sub(r"[\*\_#`\"\(\)\[\]]", "", text or "").strip()
    tokens = [t for t in cleaned.split() if t]
    if len(tokens) < 3:
        tokens = [t for t in (fallback_title or "How It Works").split() if t]

    if len(tokens) > 5:
        anchor = _pick_blue_accent_word(tokens)
        start = max(0, min(len(tokens) - 5, anchor - 2))
        # Avoid starting on trailing connectors when shifting one word forward helps
        while start + 5 < len(tokens) and re.sub(r"[^a-z]", "", tokens[start].lower()) in STOPWORDS:
            start += 1
        chosen = tokens[start:start + 5]
    else:
        chosen = tokens[:5]

    chosen = [w.strip(",.;:") for w in chosen if w.strip(",.;:")]
    if not chosen:
        chosen = ["Inside", "The", "Story"]
    # Editorial Title Case while preserving acronyms & numbers
    formatted = []
    for w in chosen:
        if w.isupper() or any(ch.isdigit() for ch in w):
            formatted.append(w)
        else:
            formatted.append(w.capitalize())
    accent_idx = _pick_blue_accent_word(formatted)
    return formatted, accent_idx


def _extract_story_context(title: str, script_text: str) -> Dict[str, Any]:
    """Extracts domain cues, numbers, and dynamic labels from any script/title."""
    full = f"{title or ''} {script_text or ''}"
    low = full.lower()

    # Detect visual hero archetype from story content using word-safe cues (never match bare substring "ai")
    is_arch = any(k in low for k in ["empire state", "skyscraper", "tower", "building", "floors", "stories", "steel", "manhattan", "construction", "bridge", "pyramid", "cathedral"])
    is_cyber = any(re.search(rf"\b{re.escape(k)}\b", low) for k in [
        "passkey", "passkeys", "phishing", "cyber", "cybersecurity", "hack", "hacker", "hackers",
        "exploit", "zero-day", "breach", "backdoor", "malware", "ransomware", "spyware",
        "2fa", "mfa", "two-factor", "authentication", "authenticator", "password", "passwords",
        "vulnerability", "cve", "payload", "pentest",
    ])
    is_hardware = any(re.search(rf"\b{re.escape(k)}\b", low) for k in [
        "chip", "transistor", "wafer", "silicon", "sand", "lithography", "gpu", "cpu", "nvidia", "blackwell"
    ]) or bool(re.search(r"\b\d+nm\b", low))
    is_ai = any(re.search(rf"\b{re.escape(k)}\b", low) for k in [
        "deepseek", "openai", "claude", "gemini", "llama", "ai", "llm", "llms",
        "reasoning", "benchmark", "gpt", "chatgpt", "neural", "open weights",
    ])

    if is_arch:
        domain = "architecture"
        origin_label = "PENNSYLVANIA MILL" if "empire state" in low else "SUPPLY HUB"
        dest_label = "MANHATTAN 34TH ST" if "empire state" in low else "BUILD SITE"
        hero_tag = "102 STORIES" if "102" in low or "empire state" in low else "SKYLINE RISE"
    elif is_cyber:
        domain = "cyber"
        if "passkey" in low or "phishing" in low:
            origin_label = "PHISHING LINK"
            dest_label = "CRYPTO PASSKEY"
            hero_tag = "PASSKEY DEFENSE"
        else:
            origin_label = "THREAT ORIGIN"
            dest_label = "TARGET HOST"
            hero_tag = "SYSTEM BREACH"
    elif is_hardware:
        domain = "hardware"
        origin_label = "SILICA WAFER"
        dest_label = "3NM PROCESSOR"
        hero_tag = "19B SWITCHES" if "19" in low else "SILICON CORE"
    elif is_ai:
        domain = "ai"
        origin_label = "SILICON VALLEY" if "silicon valley" in low else "OPEN WEIGHTS LAB"
        dest_label = "GLOBAL DEVS"
        hero_tag = "DEEPSEEK R1" if "deepseek" in low else "FRONTIER AI"
    else:
        domain = "cyber"
        origin_label = "THREAT ORIGIN"
        dest_label = "TARGET HOST"
        hero_tag = "SYSTEM BREACH"

    # Extract standalone real numbers (skipping model suffixes like R1, o3, V3, GPT-4)
    raw_nums = re.findall(r"(?<![A-Za-z\-])(\$?\d[\d,\.]*\s*(?:days?|floors?|stories|million|billion|crore|%|ms|nm|ghz|tb|gb|mb|hrs?|weeks?|years?|x)?)", full, flags=re.IGNORECASE)
    extracted_metrics: List[Tuple[str, float]] = []
    seen_labels = set()
    for item in raw_nums:
        item_clean = re.sub(r"\s+", " ", item).strip(" ,.;:")
        num_m = re.search(r"[\d,\.]+", item_clean)
        if not num_m:
            continue
        num_str_raw = num_m.group(0).strip(".,")
        try:
            val = float(num_str_raw.replace(",", ""))
        except ValueError:
            continue
        if val <= 0:
            continue
        has_unit = any(c.isalpha() or c in "%$" for c in item_clean)
        # Skip bare 4-digit calendar years (e.g. 1930, 1931, 2026) from bar-chart quantities
        if not has_unit and 1800 <= val <= 2099 and float(int(val)) == val:
            continue
        lbl = item_clean.upper()[:14]
        if lbl not in seen_labels:
            seen_labels.add(lbl)
            extracted_metrics.append((lbl, val))

    # Recognize written-out milestone numbers for Empire State / historical stories
    if "empire state" in low:
        if "four hundred ten" in low and not any("410" in lbl for lbl, _ in extracted_metrics):
            extracted_metrics.insert(0, ("410 DAYS", 410.0))
        if "hundred two" in low and not any("102" in lbl for lbl, _ in extracted_metrics):
            extracted_metrics.append(("102 FLOORS", 102.0))
        if ("three thousand four hundred" in low or "3,400" in low) and not any("3,400" in lbl for lbl, _ in extracted_metrics):
            extracted_metrics.append(("3,400 CREW", 3400.0))

    if "empire state" in low and not any("410" in lbl for lbl, _ in extracted_metrics):
        extracted_metrics.insert(0, ("410 DAYS", 410.0))
    if "empire state" in low and len(extracted_metrics) < 3:
        extracted_metrics.extend([("102 FLOORS", 102.0), ("3,400 CREW", 3400.0)])

    while len(extracted_metrics) < 3:
        if domain == "ai":
            defaults = [("5% COST", 5.0), ("97% SCORE", 97.0), ("100% OPEN", 100.0)]
        elif domain == "cyber":
            defaults = [("0 PHISH PASS", 100.0), ("AUTH BOUND", 95.0), ("100% LOCKED", 100.0)]
        else:
            defaults = [("PHASE 1", 34.0), ("PEAK RATE", 78.0), ("FINAL TARGET", 100.0)]
        extracted_metrics.append(defaults[len(extracted_metrics)])

    stamp_word = extracted_metrics[0][0]
    if len(stamp_word) > 12:
        stamp_word = stamp_word[:12]

    return {
        "domain": domain,
        "origin_label": origin_label,
        "dest_label": dest_label,
        "hero_tag": hero_tag,
        "metrics": extracted_metrics[:4],
        "stamp_word": stamp_word,
    }


def build_vox_storyboard(
    title: str,
    script_text: str,
    duration: float,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Breaks the narrative into 8-11 brisk 3-4s Vox Collage beats synchronized to audio.
    """
    ctx = _extract_story_context(title, script_text)

    # Split into sentences first, then subdivide long sentences at clause boundaries
    raw_sentences = [s.strip() for s in re.split(r"[.!?।]+", script_text or "") if len(s.strip()) > 3]
    if not raw_sentences:
        raw_sentences = [
            title or "How this remarkable breakthrough happened in record time.",
            "Every stage relied on tight coordination and precision timing.",
            "Key milestones accelerated output faster than experts predicted.",
            "That is how history was built against all odds.",
        ]

    beats_text: List[str] = []
    for sent in raw_sentences:
        words = sent.split()
        if len(words) > 14:
            clauses = [c.strip() for c in re.split(r"(?:(?<!\d),|,(?!\d)|[;—–:])+", sent) if len(c.strip().split()) >= 3]
            if len(clauses) >= 2:
                beats_text.extend(clauses)
                continue
            mid = len(words) // 2
            beats_text.append(" ".join(words[:mid]))
            beats_text.append(" ".join(words[mid:]))
        else:
            beats_text.append(sent)

    # Aim for 8-11 scenes (~3-4s each)
    target_scenes = max(7, min(11, int(round(max(20.0, duration) / 3.8))))
    while len(beats_text) < target_scenes:
        longest_idx = max(range(len(beats_text)), key=lambda i: len(beats_text[i].split()))
        wds = beats_text[longest_idx].split()
        if len(wds) < 4:
            break
        mid = len(wds) // 2
        beats_text[longest_idx:longest_idx + 1] = [" ".join(wds[:mid]), " ".join(wds[mid:])]

    if len(beats_text) > 12:
        merged: List[str] = []
        step = len(beats_text) / 11.0
        for i in range(11):
            a = int(round(i * step))
            b = int(round((i + 1) * step))
            merged.append(" ".join(beats_text[a:b]))
        beats_text = [m for m in merged if m.strip()]

    # Scene sequence matching OrionEdits Vox Collage beats without back-to-back repeats
    scene_cycle = [
        "paper_city",
        "newspaper_desk",
        "travel_map",
        "ruler_chart",
        "metric_rings",
        "archival_clipping",
        "paper_city",
        "ruler_chart",
        "travel_map",
        "newspaper_desk",
        "editorial_finale",
    ]
    offset = ((job_id or 1) - 1) % 3
    if offset == 1:
        scene_cycle[0], scene_cycle[1] = "newspaper_desk", "paper_city"
    elif offset == 2:
        scene_cycle[0], scene_cycle[2] = "paper_city", "ruler_chart"

    # Compute character-weighted start/end times across duration
    total_chars = sum(max(8, len(b)) for b in beats_text)
    timeline: List[Dict[str, Any]] = []
    cur_t = 0.0
    n_beats = len(beats_text)

    for idx, btext in enumerate(beats_text):
        if idx == n_beats - 1:
            end_t = round(duration, 3)
            scene_name = "editorial_finale"
        else:
            frac = max(8, len(btext)) / float(total_chars)
            seg_dur = max(2.6, duration * frac)
            end_t = min(round(duration - 2.5, 3), round(cur_t + seg_dur, 3))
            scene_name = scene_cycle[idx % (len(scene_cycle) - 1)]
            if idx == 0:
                scene_name = "paper_city"
            elif timeline and scene_name == timeline[-1]["scene"]:
                scene_name = scene_cycle[(idx + 1) % (len(scene_cycle) - 1)]

        hl_words, accent_idx = _extract_beat_headline(btext, title)
        timeline.append({
            "index": idx,
            "start": round(cur_t, 3),
            "end": max(round(cur_t + 0.5, 3), end_t),
            "scene": scene_name,
            "text": btext,
            "headline_words": hl_words,
            "accent_idx": accent_idx,
        })
        cur_t = timeline[-1]["end"]

    # Guarantee final beat spans until end of duration
    if timeline:
        timeline[-1]["end"] = round(duration, 3)

    return timeline, ctx


# -----------------------------------------------------------------------------
# HEADER & HEADLINE RENDERERS (ONE COBALT BLUE WORD PER SCENE)
# -----------------------------------------------------------------------------
def draw_vox_masthead(
    draw: ImageDraw.Draw,
    beat_idx: int,
    total_beats: int,
    t: float,
    duration: float,
    ctx: Dict[str, Any],
) -> None:
    fonts = load_vox_fonts()
    brand = (CHANNEL_NAME or "THE SPY").upper()

    # Top thin archival rules
    draw.line([(54, 44), (WIDTH - 54, 44)], fill=INK_BLACK, width=2)
    draw.line([(54, 114), (WIDTH - 54, 114)], fill=INK_BLACK, width=2)

    # Left pill: Channel + Essay badge
    draw.rectangle([54, 56, 405, 102], fill=INK_BLACK)
    draw.text((70, 66), f"{brand} // VOX ESSAY", fill=TORN_WHITE, font=fonts["mono_sm"])

    # Middle domain tag
    domain_label = ctx.get("hero_tag", "DOCUMENTARY")[:18]
    draw.text((428, 66), domain_label, fill=VOX_BLUE, font=fonts["mono_sm"])

    # Right scene index & progress bar
    scene_tag = f"SCENE {beat_idx + 1:02d}/{total_beats:02d}"
    draw.text((WIDTH - 220, 66), scene_tag, fill=INK_BLACK, font=fonts["mono_sm"])

    prog = clamp01(t / max(0.5, duration))
    bar_w = int((WIDTH - 108) * prog)
    draw.line([(54, 118), (54 + bar_w, 118)], fill=VOX_BLUE, width=4)

    # Subtle bottom archival folio below subtitle safe zone
    draw.line([(54, HEIGHT - 84), (WIDTH - 54, HEIGHT - 84)], fill=(195, 187, 172), width=1)
    draw.text((54, HEIGHT - 68), "ARCHIVAL COLLAGE EDITION", fill=INK_MUTED, font=fonts["mono_sm"])
    draw.text((WIDTH - 210, HEIGHT - 68), f"T+{t:04.1f}S", fill=INK_MUTED, font=fonts["mono_sm"])


def draw_vox_headline(
    draw: ImageDraw.Draw,
    words: List[str],
    accent_idx: int,
    local_p: float,
) -> None:
    """
    Draws the scene's Gloock serif headline with EXACTLY ONE word in Vox Cobalt Blue
    and an animated underline sweep beneath that word.
    """
    fonts = load_vox_fonts()
    font = fonts["serif_xl"]
    max_w = WIDTH - 140

    # Wrap words into at most 2 clean lines
    lines: List[List[Tuple[str, bool]]] = [[]]
    line_widths: List[int] = [0]

    for i, w in enumerate(words):
        is_blue = (i == accent_idx)
        ww = draw.textlength(w + " ", font=font)
        if line_widths[-1] + ww > max_w and len(lines) < 2 and lines[-1]:
            lines.append([(w, is_blue)])
            line_widths.append(int(ww))
        else:
            lines[-1].append((w, is_blue))
            line_widths[-1] += int(ww)

    # Fallback downsize if still wide
    if any(lw > max_w for lw in line_widths):
        font = fonts["serif_lg"]

    y = 148 if len(lines) == 2 else 182
    slide_y = int((1.0 - ease_out_cubic(min(1.0, local_p * 3.5))) * 18)

    for line in lines:
        total_line_w = int(sum(draw.textlength(w + " ", font=font) for w, _ in line))
        x = (WIDTH - total_line_w) // 2
        for w, is_blue in line:
            col = VOX_BLUE if is_blue else INK_BLACK
            w_width = int(draw.textlength(w, font=font))
            wb = draw.textbbox((x, y + slide_y), w, font=font)
            if is_blue:
                # Subtle animated highlighter underline under the signature blue word
                under_p = ease_out_cubic(min(1.0, max(0.0, (local_p - 0.1) * 3.2)))
                uw = int(w_width * under_p)
                if uw > 4:
                    draw.rectangle(
                        [x - 2, wb[3] + 8, x + uw + 2, wb[3] + 16],
                        fill=MUSTARD_YELLOW,
                    )
            draw.text((x, y + slide_y), w, fill=col, font=font)
            x += int(draw.textlength(w + " ", font=font))
        y += 88


# -----------------------------------------------------------------------------
# HERO CUTOUT ILLUSTRATION HELPERS (DYNAMICALLY MATCHED TO STORY DOMAIN)
# -----------------------------------------------------------------------------
def _draw_skyscraper_cutout(
    d: ImageDraw.Draw,
    cx: int,
    base_y: int,
    rise_p: float,
    accent: Tuple[int, int, int],
    scale: float = 1.0,
) -> None:
    """Draws an Art-Deco stepped skyscraper (Empire State silhouette) rising in paper tiers."""
    base_tiers = [
        (240, 140, (66, 72, 82)),
        (178, 220, (78, 86, 98)),
        (132, 210, (92, 102, 116)),
        (88, 120, (112, 124, 140)),
        (46, 85, accent),
    ]
    tiers = [(max(16, int(w * scale)), max(14, int(h * scale)), col) for w, h, col in base_tiers]
    cur_y = base_y
    total_h = sum(t[1] for t in tiers)
    revealed_h = total_h * ease_out_cubic(rise_p)
    drawn_h = 0.0

    for tw, th, col in tiers:
        if drawn_h >= revealed_h:
            break
        seg_frac = clamp01((revealed_h - drawn_h) / float(th))
        actual_h = int(th * seg_frac)
        top_y = cur_y - actual_h
        d.rectangle([cx - tw // 2, top_y, cx + tw // 2, cur_y], fill=col, outline=TORN_WHITE, width=max(1, int(3 * scale)))

        # Vintage architectural window slits
        win_w = max(4, int(10 * scale))
        win_h = max(6, int(14 * scale))
        win_step_y = max(12, int(26 * scale))
        if actual_h > win_h + 10:
            cols_n = max(2, int(tw // max(14, int(32 * scale))))
            pad_x = max(6, int(14 * scale))
            for wc in range(cols_n):
                wx = cx - tw // 2 + pad_x + wc * ((tw - pad_x * 2) // max(1, cols_n))
                for wy in range(top_y + max(6, int(12 * scale)), cur_y - win_h - 4, win_step_y):
                    d.rectangle([wx, wy, wx + win_w, wy + win_h], fill=(235, 226, 200))

        cur_y = top_y
        drawn_h += th

    # Spire + tiny crane arm at the active construction top
    if rise_p > 0.72:
        spire_h = int(115 * scale * clamp01((rise_p - 0.72) / 0.28))
        d.line([(cx, cur_y), (cx, cur_y - spire_h)], fill=STAMP_RED, width=max(2, int(6 * scale)))
        dot_r = max(4, int(8 * scale))
        d.ellipse([cx - dot_r, cur_y - spire_h - dot_r, cx + dot_r, cur_y - spire_h + dot_r], fill=MUSTARD_YELLOW)
    elif rise_p > 0.1:
        crane_h = max(18, int(54 * scale))
        crane_w = max(28, int(85 * scale))
        d.line([(cx - int(10 * scale), cur_y), (cx - int(10 * scale), cur_y - crane_h)], fill=STAMP_RED, width=max(2, int(5 * scale)))
        d.line([(cx - int(10 * scale), cur_y - crane_h), (cx + crane_w, cur_y - int(76 * scale))], fill=STAMP_RED, width=max(2, int(4 * scale)))
        d.line([(cx + int(68 * scale), cur_y - int(72 * scale)), (cx + int(68 * scale), cur_y - int(24 * scale))], fill=INK_BLACK, width=max(1, int(2 * scale)))


def _draw_tech_monolith_cutout(
    d: ImageDraw.Draw,
    cx: int,
    base_y: int,
    rise_p: float,
    accent: Tuple[int, int, int],
    scale: float = 1.0,
) -> None:
    """Draws a rising stacked microchip / server monolith cutout for AI & Cyber stories."""
    layers = 6
    layer_h = max(24, int(84 * scale))
    total_rise = layers * layer_h * ease_out_cubic(rise_p)
    for i in range(layers):
        if i * layer_h > total_rise:
            break
        w = max(72, int((240 - (i % 2) * 28) * scale))
        ly1 = int(base_y - (i * layer_h))
        ly0 = int(max(ly1 - layer_h + max(4, int(8 * scale)), base_y - total_rise))
        col = accent if i == layers - 1 else (58 + i * 12, 68 + i * 10, 84 + i * 8)
        d.rounded_rectangle([cx - w // 2, ly0, cx + w // 2, ly1], radius=max(4, int(8 * scale)), fill=col, outline=TORN_WHITE, width=max(1, int(3 * scale)))
        if ly1 - ly0 > max(14, int(26 * scale)):
            dot_r = max(3, int(6 * scale))
            dot_x = cx - w // 2 + max(8, int(18 * scale))
            mid_y = (ly0 + ly1) // 2
            d.ellipse([dot_x - dot_r, mid_y - dot_r, dot_x + dot_r, mid_y + dot_r], fill=MUSTARD_YELLOW)
            d.line([(dot_x + dot_r + 8, mid_y), (cx + w // 2 - max(8, int(20 * scale)), mid_y)], fill=TORN_WHITE, width=max(1, int(3 * scale)))


# -----------------------------------------------------------------------------
# 7 ANIMATED VOX COLLAGE SCENE WORLDS
# -----------------------------------------------------------------------------
def render_scene_paper_city(local_t: float, beat_dur: float, beat: Dict[str, Any], ctx: Dict[str, Any]) -> Image.Image:
    """Powder-blue sky cutout + drifting paper clouds + self-building skyline & rising hero cutout."""
    img = get_paper_background(seed=7).copy()
    p = clamp01(local_t / max(0.4, beat_dur))
    fonts = load_vox_fonts()

    # Build inner sky stage card (860 x 840)
    sw, sh = 860, 840
    stage = Image.new("RGB", (sw, sh), POWDER_BLUE)
    sd = ImageDraw.Draw(stage)

    # Subtle sky gradient band + halftone texture
    sd.rectangle([0, int(sh * 0.56), sw, sh], fill=POWDER_BLUE_DEEP)
    draw_halftone_overlay(sd, (0, 0, sw, int(sh * 0.48)), (158, 194, 218), spacing=24, radius=2)

    # Sun paper disc cutout
    sun_x, sun_y = 690, 140
    sd.ellipse([sun_x - 54, sun_y - 54, sun_x + 54, sun_y + 54], fill=MUSTARD_YELLOW, outline=TORN_WHITE, width=5)

    # Drifting paper clouds
    clouds = [(130, 130, 1.0), (420, 200, 0.85), (610, 265, 0.75)]
    for idx, (bx, by, sc) in enumerate(clouds):
        cx = int((bx + local_t * (28 + idx * 14)) % (sw + 180)) - 90
        cw, ch = int(145 * sc), int(54 * sc)
        sd.rounded_rectangle([cx, by, cx + cw, by + ch], radius=24, fill=TORN_WHITE)
        sd.ellipse([cx + 18, by - int(22 * sc), cx + int(82 * sc), by + int(28 * sc)], fill=TORN_WHITE)
        sd.ellipse([cx + int(56 * sc), by - int(14 * sc), cx + int(116 * sc), by + int(30 * sc)], fill=TORN_WHITE)

    # Tiny paper airplane / transit gliding across sky
    plane_x = int(-60 + (sw + 140) * ease_in_out(p))
    plane_y = int(245 - math.sin(p * math.pi) * 40)
    sd.polygon([(plane_x, plane_y), (plane_x - 42, plane_y - 14), (plane_x - 30, plane_y + 10)], fill=STAMP_RED, outline=TORN_WHITE)

    # Background silhouette skyline buildings rising staggered
    ground_y = sh - 102
    b_specs = [
        (35, 95, 205, (124, 144, 162)),
        (138, 115, 290, (98, 116, 134)),
        (262, 90, 185, SAGE_TEAL),
        (540, 100, 240, (98, 116, 134)),
        (652, 110, 300, (124, 144, 162)),
        (770, 82, 200, SAGE_TEAL),
    ]
    for bi, (bx, bw, bh, bcol) in enumerate(b_specs):
        rise = ease_out_back(clamp01((p - bi * 0.05) * 1.9))
        cur_bh = int(bh * rise)
        if cur_bh > 4:
            sd.rectangle([bx, ground_y - cur_bh, bx + bw, ground_y], fill=bcol, outline=TORN_WHITE, width=2)

    # Central Rising Hero Object (scaled cleanly so spire & beacon sit comfortably inside sky)
    hero_rise = clamp01(p * 1.35)
    if ctx["domain"] == "architecture":
        _draw_skyscraper_cutout(sd, sw // 2, ground_y, hero_rise, VOX_BLUE, scale=0.74)
    else:
        _draw_tech_monolith_cutout(sd, sw // 2, ground_y, hero_rise, VOX_BLUE, scale=0.88)

    # Cream paper street ground strip + moving vintage car/packet boxes
    sd.rectangle([0, ground_y, sw, sh], fill=PAPER_ALT)
    sd.line([(0, ground_y), (sw, ground_y)], fill=INK_BLACK, width=4)
    for ci in range(3):
        car_x = int(((ci * 310) + local_t * 150) % (sw + 100)) - 50
        car_col = VOX_BLUE if ci == 0 else (STAMP_RED if ci == 1 else MUSTARD_YELLOW)
        sd.rounded_rectangle([car_x, ground_y + 22, car_x + 56, ground_y + 46], radius=6, fill=car_col, outline=INK_BLACK, width=2)
        sd.ellipse([car_x + 6, ground_y + 42, car_x + 18, ground_y + 54], fill=INK_BLACK)
        sd.ellipse([car_x + 38, ground_y + 42, car_x + 50, ground_y + 54], fill=INK_BLACK)

    # Dynamic Metric Tag stamped on top-left of cutout
    badge_txt = ctx["metrics"][0][0] if ctx.get("metrics") else ctx["hero_tag"]
    sd.rectangle([28, 28, 28 + len(badge_txt) * 18 + 38, 78], fill=TORN_WHITE, outline=INK_BLACK, width=3)
    sd.text((46, 40), badge_txt, fill=VOX_BLUE, font=fonts["mono_md"])

    paste_torn_cutout(img, stage, (110, 428), border_px=18, angle=-1.1, add_tape=True, seed=101 + beat["index"])
    return img


def render_scene_travel_map(local_t: float, beat_dur: float, beat: Dict[str, Any], ctx: Dict[str, Any]) -> Image.Image:
    """Vintage cartographic map cutout with animated dashed route arc & moving pin."""
    img = get_paper_background(seed=13).copy()
    p = clamp01(local_t / max(0.4, beat_dur))
    fonts = load_vox_fonts()

    mw, mh = 860, 820
    m = Image.new("RGB", (mw, mh), (235, 224, 198))
    md = ImageDraw.Draw(m)

    # Powder-blue coastal ocean polygons
    md.polygon([(0, 0), (320, 0), (240, 175), (90, 265), (0, 220)], fill=POWDER_BLUE)
    md.polygon([(mw, mh), (560, mh), (610, 580), (770, 500), (mw, 540)], fill=POWDER_BLUE)

    # Cartographic lat/long grid
    for gx in range(80, mw, 110):
        md.line([(gx, 0), (gx, mh)], fill=(208, 196, 170), width=1)
    for gy in range(80, mh, 110):
        md.line([(0, gy), (mw, gy)], fill=(208, 196, 170), width=1)

    # Landmass torn paper island outlines
    md.polygon([(120, 320), (370, 240), (650, 270), (740, 470), (500, 620), (190, 590)], fill=(244, 236, 218), outline=(170, 156, 132), width=3)

    # Origin -> Destination coordinates
    p0 = (195, 535)
    p1 = (430, 220)  # Quadratic control peak
    p2 = (665, 365)

    # Draw animated dashed Bezier route arc
    arc_p = ease_out_cubic(min(1.0, p * 1.25))
    steps = 48
    max_step = max(1, int(steps * arc_p))
    prev_pt = None
    cur_marker = p0
    for si in range(max_step + 1):
        u = si / float(steps)
        qx = int((1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u ** 2 * p2[0])
        qy = int((1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u ** 2 * p2[1])
        cur_marker = (qx, qy)
        if prev_pt is not None and si % 2 == 1:
            md.line([prev_pt, (qx, qy)], fill=VOX_BLUE, width=6)
        prev_pt = (qx, qy)

    # Origin & Destination Pins
    for pin_pt, lbl, col in [
        (p0, ctx["origin_label"], INK_BLACK),
        (p2, ctx["dest_label"], STAMP_RED),
    ]:
        px, py = pin_pt
        md.ellipse([px - 16, py - 16, px + 16, py + 16], fill=col, outline=TORN_WHITE, width=4)
        box_w = max(180, len(lbl) * 15 + 32)
        bx0 = max(16, min(mw - box_w - 16, px - box_w // 2))
        by0 = py + 26
        md.rectangle([bx0, by0, bx0 + box_w, by0 + 44], fill=TORN_WHITE, outline=INK_BLACK, width=2)
        md.text((bx0 + 14, by0 + 10), lbl[:18], fill=col, font=fonts["mono_sm"])

    # Moving route shuttle diamond
    mx, my = cur_marker
    md.polygon([(mx, my - 15), (mx + 15, my), (mx, my + 15), (mx - 15, my)], fill=MUSTARD_YELLOW, outline=INK_BLACK)

    # Compass Rose in top-right
    cx, cy = mw - 95, 95
    md.ellipse([cx - 44, cy - 44, cx + 44, cy + 44], fill=TORN_WHITE, outline=INK_BLACK, width=2)
    md.polygon([(cx, cy - 34), (cx + 10, cy), (cx, cy + 34), (cx - 10, cy)], fill=STAMP_RED)
    md.text((cx - 8, cy - 58), "N", fill=INK_BLACK, font=fonts["mono_sm"])

    paste_torn_cutout(img, m, (110, 425), border_px=18, angle=1.4, add_tape=True, seed=202 + beat["index"])
    return img


def render_scene_ruler_chart(local_t: float, beat_dur: float, beat: Dict[str, Any], ctx: Dict[str, Any]) -> Image.Image:
    """Cut-out comparison bar chart growing along a physical paper ruler + counting numbers + circled winner."""
    img = get_paper_background(seed=19).copy()
    p = clamp01(local_t / max(0.4, beat_dur))
    fonts = load_vox_fonts()

    cw, ch = 860, 840
    card = Image.new("RGB", (cw, ch), (249, 245, 236))
    cd = ImageDraw.Draw(card)

    # Graph paper background grid
    for gx in range(0, cw, 40):
        cd.line([(gx, 0), (gx, ch)], fill=(228, 224, 214), width=1)
    for gy in range(0, ch, 40):
        cd.line([(0, gy), (cw, gy)], fill=(228, 224, 214), width=1)

    # Left wooden/ivory physical measuring ruler
    ruler_x0, ruler_x1 = 36, 108
    cd.rectangle([ruler_x0, 56, ruler_x1, ch - 84], fill=(234, 206, 146), outline=INK_BLACK, width=3)
    for tick_y in range(80, ch - 94, 28):
        tick_len = 34 if ((tick_y - 80) // 28) % 5 == 0 else 18
        cd.line([(ruler_x1 - tick_len, tick_y), (ruler_x1, tick_y)], fill=INK_BLACK, width=2)

    # Chart baseline
    base_y = ch - 110
    cd.line([(132, base_y), (cw - 45, base_y)], fill=INK_BLACK, width=4)

    metrics = ctx.get("metrics") or [("410 DAYS", 410.0), ("102 FLOORS", 102.0), ("3,400 CREW", 340.0)]
    bars = metrics[:3]
    max_val = max(v for _, v in bars) or 100.0
    # Ensure visually proportional heights even if scale differs wildly (e.g. 3,400 vs 102)
    bar_colors = [VOX_BLUE, MUSTARD_YELLOW, SAGE_TEAL]
    bar_w = 148
    gap = 62
    start_x = 175
    max_bar_h = 430

    peak_idx = max(range(len(bars)), key=lambda i: bars[i][1])
    peak_box = None

    for idx, (label, raw_val) in enumerate(bars):
        # Log-dampened ratio prevents smaller metrics from shrinking to tiny stubs
        ratio = max(0.28, (math.log10(raw_val + 10.0) / math.log10(max_val + 10.0)))
        anim_p = ease_out_cubic(clamp01((p - idx * 0.08) * 1.45))
        bh = int(max_bar_h * ratio * anim_p)
        bx0 = start_x + idx * (bar_w + gap)
        bx1 = bx0 + bar_w
        by0 = base_y - bh

        if bh > 6:
            cd.rectangle([bx0, by0, bx1, base_y], fill=bar_colors[idx % len(bar_colors)], outline=INK_BLACK, width=3)
            draw_halftone_overlay(cd, (bx0 + 4, by0 + 4, bx1 - 4, base_y - 4), (255, 255, 255), spacing=18, radius=1)

        # Counting tabular number above bar (handles fractional values like $0.14 cleanly)
        if raw_val < 10 and raw_val != float(int(raw_val)):
            num_str = f"{raw_val * anim_p:.2f}"
        else:
            cur_num = int(round(raw_val * anim_p))
            num_str = f"{cur_num:,}"
        cd.text((bx0 + 12, max(52, by0 - 52)), num_str, fill=VOX_BLUE if idx == peak_idx else INK_BLACK, font=fonts["mono_lg"])
        # Category label below axis
        cd.text((bx0 + 6, base_y + 18), label[:11], fill=INK_BLACK, font=fonts["mono_sm"])

        if idx == peak_idx:
            peak_box = (bx0 - 26, max(24, by0 - 88), bx1 + 26, base_y + 12)

    # Hand-drawn crimson circle around winning bar
    if peak_box and p > 0.52:
        ring_p = ease_out_cubic((p - 0.52) / 0.35)
        end_deg = int(-90 + 360 * ring_p)
        cd.arc(peak_box, start=-90, end=end_deg, fill=STAMP_RED, width=7)

    paste_torn_cutout(img, card, (110, 415), border_px=18, angle=-0.9, add_tape=True, seed=303 + beat["index"])
    return img


def render_scene_newspaper_desk(local_t: float, beat_dur: float, beat: Dict[str, Any], ctx: Dict[str, Any]) -> Image.Image:
    """1960s broadsheet newspaper landing on desk + animated ink stamp + press camera flash."""
    img = get_paper_background(seed=29).copy()
    p = clamp01(local_t / max(0.4, beat_dur))
    fonts = load_vox_fonts()

    nw, nh = 840, 860
    paper = Image.new("RGB", (nw, nh), (239, 231, 214))
    nd = ImageDraw.Draw(paper)

    # Newspaper masthead
    nd.line([(36, 36), (nw - 36, 36)], fill=INK_BLACK, width=5)
    nd.text((145, 52), "THE DAILY CHRONICLE", fill=INK_BLACK, font=fonts["serif_lg"])
    nd.line([(36, 128), (nw - 36, 128)], fill=INK_BLACK, width=3)
    nd.text((40, 138), "SPECIAL EDITION  //  ARCHIVAL RECORD  //  10 CENTS", fill=INK_MUTED, font=fonts["mono_sm"])
    nd.line([(36, 172), (nw - 36, 172)], fill=INK_BLACK, width=2)

    # Big Story Headline inside newspaper
    hl_text = " ".join(beat.get("headline_words") or ["BREAKING", "STORY"]).upper()
    nd.text((44, 198), hl_text[:28], fill=VOX_BLUE, font=fonts["serif_md"])

    # Halftone photo plate inside newspaper (scaled cleanly to stay inside photo_box)
    photo_box = [44, 285, 480, 620]
    nd.rectangle(photo_box, fill=POWDER_BLUE, outline=INK_BLACK, width=3)
    draw_halftone_overlay(nd, tuple(photo_box), (112, 148, 176), spacing=14, radius=2)
    if ctx["domain"] == "architecture":
        _draw_skyscraper_cutout(nd, 262, 610, 0.94, INK_BLACK, scale=0.35)
    else:
        _draw_tech_monolith_cutout(nd, 262, 610, 0.94, VOX_BLUE, scale=0.52)

    # Newspaper columns beside photo
    col_x = 508
    excerpt = re.sub(r"[\*\_#`]", "", beat.get("text", "")).strip()
    words = excerpt.split()
    line_y = 290
    buf = []
    for w in words[:42]:
        buf.append(w)
        if len(" ".join(buf)) >= 19:
            nd.text((col_x, line_y), " ".join(buf), fill=INK_BLACK, font=fonts["mono_sm"])
            buf = []
            line_y += 32
            if line_y > 600:
                break
    if buf and line_y <= 600:
        nd.text((col_x, line_y), " ".join(buf), fill=INK_BLACK, font=fonts["mono_sm"])

    # Bottom faux print rule bars
    for ry in range(655, 795, 28):
        line_len = nw - 90 if ry < 760 else nw - 260
        nd.rectangle([44, ry, line_len, ry + 12], fill=(210, 200, 182))

    # Animated red ink stamp slam at p >= 0.30
    if p >= 0.28:
        stamp_txt = ctx.get("stamp_word", "VERIFIED")
        stamp_img = Image.new("RGBA", (380, 120), (0, 0, 0, 0))
        sd = ImageDraw.Draw(stamp_img)
        sd.rounded_rectangle([8, 8, 372, 112], radius=10, outline=STAMP_RED + (240,), width=7, fill=(255, 250, 245, 215))
        sd.text((28, 34), stamp_txt[:13], fill=STAMP_RED + (245,), font=fonts["mono_lg"])
        stamp_rot = stamp_img.rotate(-12, expand=True, resample=Image.BICUBIC)
        p_rgba = paper.convert("RGBA")
        p_rgba.alpha_composite(stamp_rot, (410, 560))
        paper = p_rgba.convert("RGB")

    # Subtle press camera flash decay around stamp impact (0.28 -> 0.55)
    drop_y = int(410 - (1.0 - ease_out_back(min(1.0, p * 3.0))) * 45)
    tilt = -2.4 + (1.0 - ease_out_cubic(min(1.0, p * 2.5))) * 3.5
    paste_torn_cutout(img, paper, (120, drop_y), border_px=16, angle=tilt, add_tape=False, seed=404 + beat["index"])

    if 0.28 <= p <= 0.50:
        flash_alpha = int(68 * math.sin(((p - 0.28) / 0.22) * math.pi))
        if flash_alpha > 4:
            overlay = Image.new("RGBA", (WIDTH, HEIGHT), (255, 252, 242, flash_alpha))
            img.paste(overlay, (0, 0), overlay)

    return img


def render_scene_metric_rings(local_t: float, beat_dur: float, beat: Dict[str, Any], ctx: Dict[str, Any]) -> Image.Image:
    """Editorial donut ring gauge + grid of 20 cut-out paper unit silhouettes filling in."""
    img = get_paper_background(seed=37).copy()
    p = clamp01(local_t / max(0.4, beat_dur))
    fonts = load_vox_fonts()

    cw, ch = 860, 820
    card = Image.new("RGB", (cw, ch), TORN_WHITE)
    cd = ImageDraw.Draw(card)

    # Top powder-blue strip inside card
    cd.rectangle([0, 0, cw, 110], fill=POWDER_BLUE)
    cd.line([(0, 110), (cw, 110)], fill=INK_BLACK, width=3)
    tag = ctx["metrics"][0][0] if ctx.get("metrics") else "100% PACE"
    cd.text((38, 36), f"DATA BREAKDOWN // {tag}", fill=INK_BLACK, font=fonts["mono_lg"])

    # Left: Animated Filling Ring Gauge
    rcx, rcy, rr = 240, 445, 162
    cd.arc([rcx - rr, rcy - rr, rcx + rr, rcy + rr], start=0, end=360, fill=(224, 218, 206), width=36)
    fill_deg = int(320 * ease_out_cubic(min(1.0, p * 1.35)))
    if fill_deg > 2:
        cd.arc([rcx - rr, rcy - rr, rcx + rr, rcy + rr], start=-90, end=-90 + fill_deg, fill=VOX_BLUE, width=36)

    pct_val = int(100 * ease_out_cubic(min(1.0, p * 1.35)))
    cd.text((rcx - 66, rcy - 34), f"{pct_val}%", fill=INK_BLACK, font=fonts["serif_xl"])
    cd.text((rcx - 74, rcy + 42), "COMPLETION", fill=INK_MUTED, font=fonts["mono_sm"])

    # Right: Grid of 20 cut-out icons filling sequentially
    cd.text((465, 165), "SCALE & VELOCITY UNITS", fill=INK_BLACK, font=fonts["mono_md"])
    active_count = int(20 * ease_out_cubic(min(1.0, p * 1.25)))
    gx0, gy0 = 475, 240
    for idx in range(20):
        col_i = idx % 4
        row_i = idx // 4
        ix = gx0 + col_i * 88
        iy = gy0 + row_i * 98
        filled = idx < active_count
        fill_col = VOX_BLUE if filled else (225, 219, 208)
        if filled and idx >= 16:
            fill_col = STAMP_RED
        # Cutout figure (head + torso silhouette)
        cd.ellipse([ix + 12, iy, ix + 38, iy + 26], fill=fill_col)
        cd.rounded_rectangle([ix + 4, iy + 30, ix + 46, iy + 74], radius=10, fill=fill_col)

    paste_torn_cutout(img, card, (110, 420), border_px=18, angle=1.1, add_tape=True, seed=505 + beat["index"])
    return img


def render_scene_archival_clipping(local_t: float, beat_dur: float, beat: Dict[str, Any], ctx: Dict[str, Any]) -> Image.Image:
    """Typewriter index card with animated highlighter marker sweep + stepped trend line chart."""
    img = get_paper_background(seed=43).copy()
    p = clamp01(local_t / max(0.4, beat_dur))
    fonts = load_vox_fonts()

    cw, ch = 860, 820
    card = Image.new("RGB", (cw, ch), (249, 244, 232))
    cd = ImageDraw.Draw(card)

    # Index card ruled lines
    cd.line([(0, 88), (cw, 88)], fill=STAMP_RED, width=3)
    for ry in range(148, 420, 56):
        cd.line([(36, ry), (cw - 36, ry)], fill=(195, 214, 230), width=2)

    cd.text((42, 34), "ARCHIVAL FIELD NOTE // KEY QUOTE", fill=INK_MUTED, font=fonts["mono_md"])

    # Wrap beat text onto ruled index lines with animated yellow/blue highlighter swipe
    text_str = re.sub(r"[\*\_#`]", "", beat.get("text", "")).strip()
    words = text_str.split()
    lines: List[str] = []
    cur: List[str] = []
    for w in words[:26]:
        if len(" ".join(cur + [w])) <= 36:
            cur.append(w)
        else:
            lines.append(" ".join(cur))
            cur = [w]
            if len(lines) >= 4:
                break
    if cur and len(lines) < 4:
        lines.append(" ".join(cur))

    sweep_p = ease_out_cubic(min(1.0, p * 1.5))
    ty = 104
    for li, line_txt in enumerate(lines):
        if li == 0 or li == 1:
            hw = int((min(cw - 90, len(line_txt) * 16 + 24)) * sweep_p)
            if hw > 10:
                hi_col = (255, 224, 102) if li == 0 else (196, 222, 246)
                cd.rectangle([40, ty + 4, 40 + hw, ty + 38], fill=hi_col)
        cd.text((46, ty + 6), line_txt, fill=INK_BLACK, font=fonts["mono_md"])
        ty += 56

    # Bottom stepped trend line chart on dark-ink blueprint box
    chart_box = [42, 435, cw - 42, ch - 42]
    cd.rectangle(chart_box, fill=POWDER_BLUE, outline=INK_BLACK, width=3)
    cd.line([(86, ch - 95), (cw - 80, ch - 95)], fill=INK_BLACK, width=3)
    cd.line([(86, 470), (86, ch - 95)], fill=INK_BLACK, width=3)

    pts = [(92, ch - 115), (220, ch - 165), (340, ch - 150), (470, ch - 235), (600, ch - 265), (755, ch - 340)]
    drawn_len = (len(pts) - 1) * ease_out_cubic(p)
    for si in range(len(pts) - 1):
        if si >= drawn_len:
            break
        seg_f = clamp01(drawn_len - si)
        x0, y0 = pts[si]
        x1, y1 = pts[si + 1]
        ex = int(x0 + (x1 - x0) * seg_f)
        ey = int(y0 + (y1 - y0) * seg_f)
        cd.line([(x0, y0), (ex, ey)], fill=VOX_BLUE, width=8)
        cd.ellipse([x0 - 8, y0 - 8, x0 + 8, y0 + 8], fill=STAMP_RED, outline=TORN_WHITE, width=2)
        if si == len(pts) - 2 and seg_f > 0.9:
            cd.ellipse([ex - 14, ey - 14, ex + 14, ey + 14], fill=MUSTARD_YELLOW, outline=STAMP_RED, width=4)

    paste_torn_cutout(img, card, (110, 420), border_px=18, angle=-1.3, add_tape=True, seed=606 + beat["index"])
    return img


def render_scene_editorial_finale(local_t: float, beat_dur: float, beat: Dict[str, Any], ctx: Dict[str, Any]) -> Image.Image:
    """Closing Vox Collage summary seal card anchored smoothly for endless replay."""
    img = get_paper_background(seed=53).copy()
    p = clamp01(local_t / max(0.4, beat_dur))
    fonts = load_vox_fonts()

    fw, fh = 840, 780
    card = Image.new("RGB", (fw, fh), POWDER_BLUE)
    fd = ImageDraw.Draw(card)
    draw_halftone_overlay(fd, (0, 0, fw, fh), (154, 192, 218), spacing=20, radius=2)

    # Inner cream editorial plaque
    fd.rectangle([48, 56, fw - 48, fh - 56], fill=TORN_WHITE, outline=INK_BLACK, width=4)
    fd.rectangle([68, 76, fw - 68, 152], fill=INK_BLACK)
    brand = (CHANNEL_NAME or "THE SPY").upper()
    fd.text((92, 98), f"{brand} // FULL STORY ARCHIVE", fill=TORN_WHITE, font=fonts["mono_md"])

    hero_metric = ctx["metrics"][0][0] if ctx.get("metrics") else ctx["hero_tag"]
    fd.text((92, 210), hero_metric, fill=VOX_BLUE, font=fonts["serif_xl"])
    fd.line([(92, 310), (fw - 92, 310)], fill=MUSTARD_YELLOW, width=6)

    fd.text((92, 355), "FOLLOW FOR MORE VISUAL ESSAYS", fill=INK_BLACK, font=fonts["mono_lg"])
    fd.text((92, 415), "HISTORY • SCIENCE • TECHNOLOGY", fill=INK_MUTED, font=fonts["mono_md"])

    # Animated editorial checkmark seal
    seal_scale = ease_out_back(min(1.0, p * 1.8))
    sr = int(68 * seal_scale)
    if sr > 10:
        sx, sy = fw - 165, fh - 165
        fd.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=STAMP_RED, outline=INK_BLACK, width=4)
        if sr > 40:
            fd.text((sx - 36, sy - 14), "VOX", fill=TORN_WHITE, font=fonts["mono_md"])

    paste_torn_cutout(img, card, (120, 440), border_px=18, angle=0.6, add_tape=True, seed=707)
    return img


# -----------------------------------------------------------------------------
# PUBLIC ENTRYPOINT: RENDER FULL VOX COLLAGE VIDEO
# -----------------------------------------------------------------------------
def render_vox_collage_frame(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
    suppress_first_headline: bool = True,
) -> Image.Image:
    """Renders a single 1080x1920 Vox Collage frame at timestamp `t`."""
    active_beat = timeline[-1]
    for b in timeline:
        if b["start"] <= t < b["end"]:
            active_beat = b
            break

    beat_dur = max(0.4, active_beat["end"] - active_beat["start"])
    local_t = max(0.0, t - active_beat["start"])
    local_p = clamp01(local_t / beat_dur)
    scene_name = active_beat.get("scene", "paper_city")

    renderers = {
        "paper_city": render_scene_paper_city,
        "travel_map": render_scene_travel_map,
        "ruler_chart": render_scene_ruler_chart,
        "newspaper_desk": render_scene_newspaper_desk,
        "metric_rings": render_scene_metric_rings,
        "archival_clipping": render_scene_archival_clipping,
        "editorial_finale": render_scene_editorial_finale,
    }
    fn = renderers.get(scene_name, render_scene_paper_city)
    img = fn(local_t, beat_dur, active_beat, ctx)
    d = ImageDraw.Draw(img)

    draw_vox_masthead(d, active_beat["index"], len(timeline), t, duration, ctx)
    # On beat 0 when video_compositor overlays the taped hook title card, leave headline band clear
    if not (suppress_first_headline and active_beat["index"] == 0 and t < 3.6):
        draw_vox_headline(d, active_beat["headline_words"], active_beat["accent_idx"], local_p)

    return img


def generate_vox_collage_video(
    duration: float,
    output_path: str,
    ffmpeg_bin: str,
    title: str = "",
    script_text: Optional[str] = None,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> List[Dict[str, Any]]:
    """
    Renders a complete 9:16 Vox Collage visual track via rawvideo -> FFmpeg
    and returns the generated storyboard timeline (used for transition SFX cues).
    """
    timeline, ctx = build_vox_storyboard(
        title=title,
        script_text=script_text or "",
        duration=duration,
        word_timings=word_timings,
        job_id=job_id,
    )
    ctx["hero_plate"] = hybrid_art_engine.generate_hero_plate(title or ctx.get("hero_tag", ""), visual_style="vox_collage")
    fps = get_render_fps()
    encode_frames_ffmpeg(
        duration=duration,
        fps=fps,
        render_fn=lambda ts: render_scene_frame_safe(ts, duration, timeline, ctx),
        output_path=output_path,
        ffmpeg_bin=ffmpeg_bin,
    )
    return timeline


def render_scene_frame_safe(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
) -> Image.Image:
    return render_vox_collage_frame(t, duration, timeline, ctx, suppress_first_headline=True)
