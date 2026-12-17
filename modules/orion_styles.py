from __future__ import annotations

import math
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from config import CACHE_DIR, FONTS_DIR
from modules.database import db
from modules.subtitles import SubtitleEngine, format_ass_time

WIDTH = 1080
HEIGHT = 1920
FPS = 24

ORION_STYLE_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "orion_billboard",
        "name": "Billboard (Giant-Word Head-Locked Podcast)",
        "badge": "BILLBOARD",
        "default_color": "gold",
        "colors": {
            "gold": {"accent": (250, 204, 21), "secondary": (255, 255, 255), "ass": "&H0015CCFA&", "grade": "eq=contrast=1.08:saturation=1.12"},
            "red": {"accent": (239, 68, 68), "secondary": (255, 255, 255), "ass": "&H004444EF&", "grade": "eq=contrast=1.10:saturation=1.15"},
            "orange": {"accent": (249, 115, 22), "secondary": (255, 255, 255), "ass": "&H001673F9&", "grade": "eq=contrast=1.08:saturation=1.14"},
            "lime": {"accent": (132, 204, 22), "secondary": (255, 255, 255), "ass": "&H0016CC84&", "grade": "eq=contrast=1.08:saturation=1.12"},
            "blue": {"accent": (56, 189, 248), "secondary": (255, 255, 255), "ass": "&H00F8BD38&", "grade": "eq=contrast=1.08:saturation=1.10"},
        },
        "font": "Impact.ttf",
        "ass_font": "Impact",
    },
    {
        "id": "orion_layercut",
        "name": "Layercut (Layered Motion-Graphics & Charts)",
        "badge": "LAYERCUT",
        "default_color": "silver",
        "colors": {
            "silver": {"accent": (226, 232, 240), "secondary": (56, 189, 248), "ass": "&H00F0E8E2&", "grade": "eq=contrast=1.10:saturation=0.92"},
            "gold": {"accent": (251, 191, 36), "secondary": (254, 243, 199), "ass": "&H0024BFFB&", "grade": "eq=contrast=1.08:saturation=1.10"},
            "blue": {"accent": (56, 189, 248), "secondary": (191, 219, 254), "ass": "&H00F8BD38&", "grade": "eq=contrast=1.10:saturation=1.08"},
        },
        "font": "Anton.ttf",
        "ass_font": "Anton",
    },
    {
        "id": "orion_spiral",
        "name": "Spiral (Violet/Lime Glass Ribbon & Frosted Cards)",
        "badge": "SPIRAL",
        "default_color": "violet",
        "colors": {
            "violet": {"accent": (168, 85, 247), "secondary": (245, 243, 255), "ass": "&H00F755A8&", "grade": "colorbalance=bs=0.18:rs=0.10,eq=brightness=-0.08:contrast=1.12"},
            "lime": {"accent": (132, 204, 22), "secondary": (247, 254, 231), "ass": "&H0016CC84&", "grade": "colorbalance=gs=0.16,eq=brightness=-0.08:contrast=1.12"},
        },
        "font": "BebasNeue.ttf",
        "ass_font": "Bebas Neue",
    },
    {
        "id": "orion_wine",
        "name": "Wine (Wine-Red Studio, Trend Line & Gold Orb)",
        "badge": "WINE",
        "default_color": "wine",
        "colors": {
            "wine": {"accent": (244, 63, 94), "secondary": (251, 191, 36), "ass": "&H0094BAFF&", "grade": "colorbalance=rs=0.22:gs=-0.06:bs=-0.02,eq=brightness=-0.08:contrast=1.14"},
            "blue": {"accent": (59, 130, 246), "secondary": (251, 191, 36), "ass": "&H00F6823B&", "grade": "colorbalance=bs=0.22:rs=-0.05,eq=brightness=-0.08:contrast=1.14"},
        },
        "font": "ArchivoBlack.ttf",
        "ass_font": "Archivo Black",
    },
    {
        "id": "orion_aurora",
        "name": "Aurora (Warm Gold Karaoke, Pull Quotes & Timeline)",
        "badge": "AURORA",
        "default_color": "gold",
        "colors": {
            "gold": {"accent": (245, 158, 11), "secondary": (254, 243, 199), "ass": "&H000BD7FF&", "grade": "colorbalance=rs=0.12:gs=0.06:bs=-0.10,eq=brightness=-0.06:contrast=1.10"},
        },
        "font": "Anton.ttf",
        "ass_font": "Anton",
    },
]


def is_orion_style(style_name: Optional[str]) -> bool:
    if not style_name:
        return False
    return any(s["id"] == style_name.lower().strip() for s in ORION_STYLE_CATALOG)


def get_orion_spec(style_id: str, accent_color: Optional[str] = None) -> Dict[str, Any]:
    for spec in ORION_STYLE_CATALOG:
        if spec["id"] == (style_id or "").lower().strip():
            colors = spec["colors"]
            chosen_key = (accent_color or "").lower().strip()
            if chosen_key not in colors:
                chosen_key = spec["default_color"]
            out = dict(spec)
            out["active_color_key"] = chosen_key
            out["palette"] = colors[chosen_key]
            return out
    return get_orion_spec("orion_billboard")


def _load_font(font_file: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        FONTS_DIR / font_file,
        FONTS_DIR / "Anton.ttf",
        FONTS_DIR / "Impact.ttf",
        FONTS_DIR / "ArchivoBlack.ttf",
        FONTS_DIR / "SansBold.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for p in candidates:
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                pass
    return ImageFont.load_default()


def _extract_key_beats(
    word_timings: List[Dict[str, Any]],
    script_text: str,
    duration: float
) -> List[Dict[str, Any]]:
    """Extracts 4-8 phrase beats with a hero power-word per beat for Orion motion graphics."""
    stop_words = {
        "the", "and", "that", "this", "with", "from", "your", "have", "just", "will",
        "they", "their", "about", "what", "when", "where", "which", "into", "over",
        "podcast", "video", "short", "shorts", "suno", "dekho", "samjho", "lekin",
        "aur", "hai", "hain", "mein", "par", "liye", "kya", "nahi", "kar", "kiya",
        "ek", "se", "ko", "ka", "ki", "ke", "toh", "bhi", "yeh", "woh", "aap", "tum",
        "agar", "lagta", "sirf", "baat", "bahut", "bada", "sach", "saamne", "aaya"
    }
    words = word_timings or []
    if not words and script_text:
        toks = script_text.split()
        step = max(0.2, duration / max(1, len(toks)))
        words = [
            {"word": w, "start": round(i * step, 2), "end": round((i + 1) * step, 2)}
            for i, w in enumerate(toks)
        ]

    if not words:
        return [{"start": 0.0, "end": duration, "hero": "INSIGHT", "phrase": script_text or "PODCAST"}]

    chunk_size = max(4, min(7, len(words) // 5 or 4))
    beats: List[Dict[str, Any]] = []
    for i in range(0, len(words), chunk_size):
        grp = words[i:i + chunk_size]
        phrase = " ".join(w["word"] for w in grp)
        clean_tokens = [re.sub(r"[^\w]", "", w["word"]).upper() for w in grp]
        candidates = [t for t in clean_tokens if len(t) >= 4 and t.lower() not in stop_words]
        hero = max(candidates, key=len) if candidates else (max(clean_tokens, key=len) if clean_tokens else "INSIGHT")
        beats.append({
            "start": float(grp[0]["start"]),
            "end": float(grp[-1]["end"]) + 0.15,
            "hero": hero[:14],
            "phrase": phrase,
            "words": [re.sub(r"[^\w'!?.,-]", "", w["word"]) for w in grp]
        })
    if beats:
        beats[-1]["end"] = max(beats[-1]["end"], duration)
    return beats


class OrionStyleRenderer:
    """
    Implements the 5 OrionEdits Podcast Motion-Graphics Styles (Billboard, Layercut, Spiral, Wine, Aurora)
    using pure Pillow + FFmpeg so podcast speakers stay in frame with layered kinetic motion graphics.
    """

    def __init__(self):
        self.cache_dir = CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def generate_orion_ass_subtitles(
        self,
        word_timings: List[Dict[str, Any]],
        job_id: int,
        style_id: str,
        accent_color: Optional[str] = None
    ) -> str:
        """Creates Orion-styled ASS subtitles (Aurora gold karaoke pill, Wine peach/gold, Billboard neon, etc.)."""
        spec = get_orion_spec(style_id, accent_color)
        ass_highlight = spec["palette"]["ass"]
        font_name = spec["ass_font"]
        sub_engine = SubtitleEngine()
        ass_path = sub_engine.output_dir / f"subs_orion_{job_id}.ass"

        clean_timings: List[Dict[str, Any]] = []
        for wt in (word_timings or []):
            w_txt = str(wt.get("word", "")).strip()
            if not w_txt or w_txt in ("[Music]", "[Applause]", ">>"):
                continue
            st = max(0.0, float(wt.get("start", 0.0)))
            en = max(st + 0.06, float(wt.get("end", st + 0.25)))
            clean_timings.append({"word": w_txt, "start": round(st, 3), "end": round(en, 3)})

        clean_timings.sort(key=lambda x: x["start"])
        for i in range(len(clean_timings) - 1):
            if clean_timings[i]["end"] > clean_timings[i + 1]["start"]:
                clean_timings[i]["end"] = round(max(clean_timings[i]["start"] + 0.05, clean_timings[i + 1]["start"]), 3)
                if clean_timings[i + 1]["start"] < clean_timings[i]["end"]:
                    clean_timings[i + 1]["start"] = clean_timings[i]["end"]

        phrases = sub_engine.group_words_into_phrases(clean_timings, words_per_phrase=3)
        # Aurora uses a darker pill background (BorderStyle=3); Billboard/Wine/Layercut/Spiral use crisp outline
        border_style = 3 if style_id == "orion_aurora" else 1
        back_col = "&HAA08080C&" if style_id == "orion_aurora" else "&H80000000&"
        outline_w = 10 if style_id == "orion_aurora" else 7
        margin_v = 340 if style_id in ("orion_billboard", "orion_wine", "orion_aurora") else 360

        header = f"""[Script Info]
Title: OrionEdits Style Subtitles ({spec['badge']})
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: OrionSub,{font_name},76,&H00FFFFFF,{ass_highlight},&H00000000,{back_col},-1,0,0,0,100,100,2,0,{border_style},{outline_w},3,2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        events = []
        last_end_sec = 0.0
        for phrase in phrases:
            p_words = phrase["words"]
            for cur_i, cur_w in enumerate(p_words):
                s_val = max(last_end_sec, float(cur_w["start"]))
                e_val = max(s_val + 0.06, float(cur_w["end"]))
                last_end_sec = e_val
                st = format_ass_time(s_val)
                en = format_ass_time(e_val)
                parts = []
                for idx, w in enumerate(p_words):
                    txt = w["word"].upper()
                    if idx == cur_i:
                        parts.append(r"{\c" + ass_highlight + r"\fscx112\fscy112}" + txt + r"{\r}")
                    else:
                        parts.append(r"{\c&H00FFFFFF&}" + txt + r"{\r}")
                events.append(f"Dialogue: 0,{st},{en},OrionSub,,0,0,0,,{' '.join(parts)}")

        with open(ass_path, "w", encoding="utf-8") as f:
            f.write(header + "\n".join(events) + "\n")
        return str(ass_path)

    def _draw_billboard_frame(
        self,
        t: float,
        beat: Dict[str, Any],
        palette: Dict[str, Any],
        persons_label: str,
        fonts: Dict[str, Any]
    ) -> Image.Image:
        img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        acc = palette["accent"]
        sec = palette["secondary"]

        # Dynamic top header pill
        hdr_txt = f"BILLBOARD // {persons_label[:26].upper()}"
        hbox = d.textbbox((64, 54), hdr_txt, font=fonts["sm"])
        d.rounded_rectangle([44, 42, min(1036, hbox[2] + 24), 98], radius=12, fill=(10, 12, 20, 220), outline=acc + (225,), width=2)
        d.text((64, 54), hdr_txt, fill=acc + (255,), font=fonts["sm"])

        # Giant word behind/above head (y: 120..360) sliding in on beat entry
        beat_age = max(0.0, t - beat["start"])
        slide_x = int(max(0.0, 1.0 - min(1.0, beat_age * 4.5)) * 220)
        blink_alpha = 235 if int(t * 6) % 2 == 0 or beat_age > 0.35 else 155
        hero = beat["hero"]
        # Ghost/hollow neon effect via outline + translucent fill
        d.text((65 - slide_x, 125), hero, fill=acc + (48,), font=fonts["giant"], stroke_width=6, stroke_fill=acc + (blink_alpha,))

        # Thin key-word accent tag placed cleanly in upper-left below giant word (never colliding with bottom ASS subs)
        spk_txt = f"SPEAKING: {persons_label[:26].upper()}"
        sbox = d.textbbox((80, 302), spk_txt, font=fonts["xs"])
        d.rounded_rectangle([60, 290, min(980, sbox[2] + 24), 344], radius=10, fill=(0, 0, 0, 175), outline=acc + (225,), width=2)
        d.text((80, 302), spk_txt, fill=acc + (255,), font=fonts["xs"])

        # Podcast avatar chat reply pill at bottom (y: 1680..1810)
        d.rounded_rectangle([60, 1680, 1020, 1805], radius=22, fill=(255, 255, 255, 232), outline=acc + (255,), width=3)
        d.ellipse([82, 1702, 162, 1782], fill=(15, 23, 42, 255), outline=acc + (255,), width=3)
        d.text((97, 1723), ">_", fill=acc + (255,), font=fonts["med"])
        d.text((185, 1702), persons_label[:30], fill=(15, 23, 42, 255), font=fonts["sm"])
        reply_txt = beat["phrase"][:38]
        rbox = d.textbbox((205, 1749), reply_txt, font=fonts["xs"])
        d.rounded_rectangle([185, 1740, min(995, rbox[2] + 22), 1784], radius=14, fill=acc + (245,))
        d.text((205, 1749), reply_txt, fill=(10, 12, 20, 255), font=fonts["xs"])
        return img

    def _draw_layercut_frame(
        self,
        t: float,
        beat: Dict[str, Any],
        palette: Dict[str, Any],
        persons_label: str,
        fonts: Dict[str, Any]
    ) -> Image.Image:
        img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        acc = palette["accent"]
        sec = palette["secondary"]

        # Big word behind head at top (y: 105)
        d.text((64, 105), beat["hero"], fill=acc + (75,), font=fonts["giant"], stroke_width=4, stroke_fill=acc + (220,))

        # Glass notification / search bar plate beside speaker (y: 340..445)
        typed_len = min(len(beat["phrase"]), max(4, int((t - beat["start"]) * 28)))
        search_txt = beat["phrase"][:typed_len]
        d.rounded_rectangle([60, 345, 760, 425], radius=16, fill=(15, 23, 42, 205), outline=acc + (200,), width=2)
        d.text((84, 370), f"> {search_txt[:34]}", fill=sec + (245,), font=fonts["sm"])

        # Background radar / rising chart vector plate on right side (y: 460..690)
        d.rounded_rectangle([720, 455, 1030, 680], radius=18, fill=(10, 16, 30, 195), outline=acc + (170,), width=2)
        d.text((742, 474), "LIVE TELEMETRY", fill=acc + (235,), font=fonts["xs"])
        pts = []
        for k in range(6):
            px = 745 + k * 50
            py = 635 - int(35 + 45 * abs(math.sin(t * 2.2 + k * 0.7)))
            pts.append((px, py))
        d.line(pts, fill=acc + (245,), width=4)
        for px, py in pts:
            d.ellipse([px - 5, py - 5, px + 5, py + 5], fill=sec + (255,))

        # Bottom glass accent card
        d.rounded_rectangle([60, 1715, 1020, 1835], radius=18, fill=(12, 18, 34, 215), outline=acc + (210,), width=2)
        d.text((86, 1736), f"LAYERCUT // {persons_label[:30].upper()}", fill=acc + (245,), font=fonts["xs"])
        d.text((86, 1775), beat["phrase"][:44], fill=(248, 250, 252, 245), font=fonts["sm"])
        return img

    def _draw_spiral_frame(
        self,
        t: float,
        beat: Dict[str, Any],
        palette: Dict[str, Any],
        persons_label: str,
        fonts: Dict[str, Any]
    ) -> Image.Image:
        img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        acc = palette["accent"]

        # Glowing glass spiral ribbon sweeping behind/around upper & mid frame
        ribbon_pts = []
        for step in range(42):
            u = step / 41.0
            rx = int(WIDTH / 2 + 430 * math.sin(u * math.pi * 2.4 + t * 2.0))
            ry = int(200 + u * 1180)
            ribbon_pts.append((rx, ry))
        d.line(ribbon_pts, fill=acc + (95,), width=34)
        d.line(ribbon_pts, fill=(255, 255, 255, 140), width=6)

        # Frosted cream card behind head with rows lighting up as spoken (y: 120..410)
        d.rounded_rectangle([70, 115, 1010, 405], radius=22, fill=(250, 248, 242, 210), outline=acc + (245,), width=3)
        d.text((98, 138), f"SPIRAL // {persons_label[:28].upper()}", fill=(24, 24, 36, 255), font=fonts["sm"])
        rows = (beat.get("words") or [beat["hero"]])[:3]
        beat_age = max(0.0, t - beat["start"])
        for r_i, rw in enumerate(rows):
            ry = 192 + r_i * 64
            lit = beat_age >= r_i * 0.35
            row_fill = acc + (235,) if lit else (226, 232, 240, 180)
            txt_col = (255, 255, 255, 255) if lit else (51, 65, 85, 235)
            d.rounded_rectangle([96, ry, 984, ry + 50], radius=12, fill=row_fill)
            d.text((118, ry + 10), f"{'✓' if lit else '•'} {rw.upper()}", fill=txt_col, font=fonts["sm"])

        # Abstract glass tile cut pill every ~2.5s
        if int(t / 2.5) % 2 == 1:
            d.rounded_rectangle([140, 1280, 940, 1390], radius=20, fill=(20, 10, 38, 200), outline=acc + (235,), width=3)
            d.text((180, 1312), beat["hero"], fill=(255, 255, 255, 250), font=fonts["med"])
        return img

    def _draw_wine_frame(
        self,
        t: float,
        duration: float,
        beat: Dict[str, Any],
        palette: Dict[str, Any],
        persons_label: str,
        fonts: Dict[str, Any]
    ) -> Image.Image:
        img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        acc = palette["accent"]
        gold = palette["secondary"]
        progress = min(1.0, max(0.0, t / max(1.0, duration)))

        # Thin wine rim border
        d.rectangle([18, 18, WIDTH - 18, HEIGHT - 18], outline=acc + (190,), width=4)

        if progress < 0.25:
            # Part 1: Frosted Glass Phone Card with hook word popping in
            d.rounded_rectangle([70, 110, 740, 470], radius=28, fill=(24, 12, 18, 220), outline=acc + (240,), width=3)
            d.text((105, 145), f"SPEAKING: {persons_label[:26].upper()}", fill=gold + (245,), font=fonts["xs"])
            d.text((105, 215), beat["hero"], fill=(255, 255, 255, 255), font=fonts["big"])
            d.text((105, 325), beat["phrase"][:34], fill=(248, 200, 210, 235), font=fonts["sm"])
        elif progress < 0.52:
            # Part 2: Red/Gold Trend Line Card
            d.rounded_rectangle([70, 120, 1010, 440], radius=22, fill=(26, 10, 16, 220), outline=acc + (230,), width=3)
            d.text((100, 148), "SIGNAL TREND", fill=gold + (245,), font=fonts["sm"])
            pts = [(110 + k * 140, 380 - int((k ** 1.4) * 14 + 25 * math.sin(t * 4 + k))) for k in range(7)]
            line_col = gold if int(t * 2) % 2 == 0 else acc
            d.line(pts, fill=line_col + (250,), width=7)
            d.text((100, 385), beat["phrase"][:38], fill=(255, 255, 255, 240), font=fonts["sm"])
        elif progress < 0.78:
            # Part 3: Gold Orb + fanned glass cards
            cx, cy = 540, 290
            r_orb = 75 + int(12 * math.sin(t * 5))
            d.ellipse([cx - r_orb, cy - r_orb, cx + r_orb, cy + r_orb], fill=gold + (210,), outline=(255, 255, 255, 220), width=4)
            words = (beat.get("words") or [beat["hero"]])[:4]
            for idx, w in enumerate(words):
                ang = (idx - 1.5) * 0.42 + math.sin(t * 2) * 0.08
                bx = int(cx + math.sin(ang) * 320) - 120
                by = int(cy + math.cos(ang) * 130)
                d.rounded_rectangle([bx, by, bx + 240, by + 64], radius=14, fill=(30, 12, 20, 215), outline=gold + (235,), width=2)
                d.text((bx + 20, by + 16), w.upper()[:12], fill=(255, 255, 255, 255), font=fonts["sm"])
        else:
            # Part 4: Heavy Closing Punch Word huge above speaker
            d.text((70, 130), beat["hero"], fill=gold + (245,), font=fonts["giant"], stroke_width=6, stroke_fill=(20, 6, 10, 255))

        # Dynamically sized gold keyword pill at bottom
        pill_txt = f"{beat['hero']} // {persons_label[:22].upper()}"
        pbox = d.textbbox((0, 0), pill_txt, font=fonts["sm"])
        pw = min(940, (pbox[2] - pbox[0]) + 64)
        px0 = (WIDTH - pw) // 2
        d.rounded_rectangle([px0, 1745, px0 + pw, 1815], radius=999, fill=gold + (245,))
        d.text((px0 + 32, 1762), pill_txt, fill=(20, 6, 10, 255), font=fonts["sm"])
        return img

    def _draw_aurora_frame(
        self,
        t: float,
        beat: Dict[str, Any],
        palette: Dict[str, Any],
        persons_label: str,
        fonts: Dict[str, Any]
    ) -> Image.Image:
        img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        gold = palette["accent"]
        cream = palette["secondary"]

        # Warm amber glow rings behind top subject
        cx, cy = 540, 270
        for rad in (170, 230, 290):
            pulse = int(12 * math.sin(t * 2.5 + rad))
            d.ellipse([cx - rad - pulse, cy - rad - pulse, cx + rad + pulse, cy + rad + pulse], outline=gold + (95,), width=3)

        # Big warm cream & gold thought word at top
        d.text((64, 110), beat["hero"], fill=cream + (140,), font=fonts["giant"], stroke_width=4, stroke_fill=gold + (235,))

        # Pull quote / timeline card in upper-mid right or periodic landing-page beat
        if int(t / 3.0) % 2 == 0:
            d.rounded_rectangle([60, 1690, 1020, 1825], radius=20, fill=(18, 14, 10, 215), outline=gold + (225,), width=2)
            d.text((88, 1712), f"AURORA // {persons_label[:26].upper()}", fill=gold + (245,), font=fonts["xs"])
            d.text((88, 1752), f"“{beat['phrase'][:44]}”", fill=cream + (245,), font=fonts["sm"])
        else:
            # Timeline / Hero card strip
            d.rounded_rectangle([60, 1690, 1020, 1825], radius=20, fill=(28, 20, 12, 225), outline=cream + (200,), width=2)
            for step_i in range(3):
                sx = 110 + step_i * 310
                active = step_i <= (int(t) % 3)
                d.ellipse([sx, 1728, sx + 28, 1756], fill=gold + (255,) if active else (100, 90, 70, 180))
                if step_i < 2:
                    d.line([(sx + 34, 1742), (sx + 300, 1742)], fill=gold + (150,), width=3)
            d.text((110, 1776), f"KEY TAKEAWAY: {beat['hero']}", fill=cream + (245,), font=fonts["sm"])
        return img

    def render_orion_video(
        self,
        job_id: int,
        style_id: str,
        raw_podcast_video: Optional[str],
        audio_path: str,
        word_timings: List[Dict[str, Any]],
        script_text: str,
        persons_label: str,
        output_path: str,
        ffmpeg_bin: str = "ffmpeg",
        accent_color: Optional[str] = None,
        fallback_cyber_bg: Optional[str] = None,
        preserve_sync: bool = True
    ) -> str:
        """
        Renders a complete 1080x1920 OrionEdits-styled Podcast Short:
        - Graded 9:16 podcast speakers video (or fallback backdrop)
        - Animated RGBA Pillow motion-graphics overlay synchronized to spoken word timings
        - Orion-styled ASS karaoke/kinetic subtitles + audio track
        """
        from modules.video_compositor import video_compositor

        spec = get_orion_spec(style_id, accent_color)
        palette = spec["palette"]
        audio_dur = video_compositor.get_audio_duration(audio_path)
        duration = audio_dur if (preserve_sync and raw_podcast_video) else (audio_dur + 0.6)

        # 1. Prepare graded 9:16 base video featuring the podcast persons
        graded_base = self.cache_dir / f"orion_base_{job_id}.mp4"
        base_source = raw_podcast_video if (raw_podcast_video and os.path.exists(raw_podcast_video)) else fallback_cyber_bg

        speaker_timeline: List[Dict[str, Any]] = []
        if base_source and os.path.exists(base_source):
            grade = palette["grade"]
            sync_mode = bool(preserve_sync and raw_podcast_video and base_source == raw_podcast_video)
            pad_f = ",tpad=stop_mode=clone:stop_duration=2" if sync_mode else ""
            in_flags = ["-i", base_source] if sync_mode else ["-stream_loop", "-1", "-i", base_source]

            if raw_podcast_video and base_source == raw_podcast_video:
                from modules.speaker_tracker import speaker_tracker
                p_list = [p.strip() for p in re.split(r"\s*(?:&|,)\s*", persons_label or "") if p.strip()]
                track = speaker_tracker.track_speaker_crop_timeline(base_source, persons=p_list, ffmpeg_bin=ffmpeg_bin)
                speaker_timeline = track["timeline"]
                crop_part = track["crop_filter"]
            else:
                crop_part = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"

            vf = f"{crop_part},{grade}{pad_f},fps={FPS}"
            cmd_base = [
                ffmpeg_bin, "-y",
                *in_flags,
                "-t", f"{duration:.2f}",
                "-vf", vf,
                "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-pix_fmt", "yuv420p",
                str(graded_base)
            ]
            subprocess.run(cmd_base, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        else:
            # Pure color gradient fallback if neither video nor cyber bg exists
            subprocess.run([
                ffmpeg_bin, "-y",
                "-f", "lavfi", "-i", f"color=c=0x090E1A:s={WIDTH}x{HEIGHT}:r={FPS}:d={duration:.2f}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(graded_base)
            ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        # 2. Generate Orion-styled ASS subtitles
        ass_path = self.generate_orion_ass_subtitles(word_timings, job_id, style_id, accent_color)
        escaped_ass = ass_path.replace("\\", "/").replace(":", "\\:")
        escaped_fonts = str(FONTS_DIR).replace("\\", "/").replace(":", "\\:")

        # 3. Prepare fonts & phrase beats
        fonts = {
            "giant": _load_font(spec["font"], 126),
            "big": _load_font(spec["font"], 82),
            "med": _load_font(spec["font"], 50),
            "thin": _load_font("SansBold.ttf", 38),
            "sm": _load_font("SansBold.ttf", 28),
            "xs": _load_font("SansBold.ttf", 22),
        }
        beats = _extract_key_beats(word_timings, script_text, duration)

        # 4. Pipe RGBA motion-graphics overlay frames into FFmpeg to composite base + graphics + subtitles + audio
        fade_out_st = max(0.5, duration - 0.45)
        filter_complex = (
            f"[0:v][1:v]overlay=0:0:shortest=1[with_gfx];"
            f"[with_gfx]subtitles='{escaped_ass}':fontsdir='{escaped_fonts}',"
            f"fade=t=in:st=0:d=0.20,fade=t=out:st={fade_out_st:.2f}:d=0.45[outv];"
            f"[2:a]afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out_st:.2f}:d=0.45[outa]"
        )
        cmd_final = [
            ffmpeg_bin, "-y",
            "-i", str(graded_base),
            "-f", "rawvideo", "-vcodec", "rawvideo",
            "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgba", "-r", str(FPS),
            "-i", "-",
            "-i", audio_path,
            "-filter_complex", filter_complex,
            "-map", "[outv]", "-map", "[outa]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest",
            output_path
        ]

        total_frames = int(duration * FPS) + 1
        proc = subprocess.Popen(cmd_final, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for f_idx in range(total_frames):
                t = f_idx / float(FPS)
                active_beat = beats[-1]
                for b in beats:
                    if b["start"] <= t <= b["end"]:
                        active_beat = b
                        break

                active_speaker = persons_label
                for st_seg in speaker_timeline:
                    if st_seg["start"] <= t <= st_seg["end"]:
                        active_speaker = st_seg.get("speaker_name") or persons_label
                        break

                if style_id == "orion_billboard":
                    overlay_img = self._draw_billboard_frame(t, active_beat, palette, active_speaker, fonts)
                elif style_id == "orion_layercut":
                    overlay_img = self._draw_layercut_frame(t, active_beat, palette, active_speaker, fonts)
                elif style_id == "orion_spiral":
                    overlay_img = self._draw_spiral_frame(t, active_beat, palette, active_speaker, fonts)
                elif style_id == "orion_wine":
                    overlay_img = self._draw_wine_frame(t, duration, active_beat, palette, active_speaker, fonts)
                else:
                    overlay_img = self._draw_aurora_frame(t, active_beat, palette, active_speaker, fonts)

                proc.stdin.write(overlay_img.tobytes())
        finally:
            if proc.stdin:
                proc.stdin.close()
            _, err_bytes = proc.communicate()

        try:
            if graded_base.exists():
                graded_base.unlink()
        except Exception:
            pass

        if proc.returncode != 0:
            raise RuntimeError(f"Orion render ({style_id}) failed: {err_bytes.decode(errors='ignore')[-400:]}")

        db.log("INFO", "OrionStyleRenderer", f"Rendered {spec['badge']} ({spec['active_color_key']}) Short: {Path(output_path).name}")
        return output_path


orion_renderer = OrionStyleRenderer()
