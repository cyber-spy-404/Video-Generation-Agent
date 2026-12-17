import math
import re
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw

from config import CHANNEL_NAME
from modules.hybrid_art import hybrid_art_engine
from modules.render_utils import (
    HEIGHT,
    WIDTH,
    encode_frames_ffmpeg,
    get_dark_studio_backdrop,
    get_render_fps,
    load_rounded_art_plate,
    load_studio_fonts,
)
from modules.vox_collage_generator import (
    _extract_beat_headline,
    _extract_story_context,
    clamp01,
    ease_in_out,
    ease_out_back,
    ease_out_cubic,
)

# -----------------------------------------------------------------------------
# SAAS LAUNCH STUDIO PALETTE (Obsidian + Acid Lime + Electric Ice Cyan)
# -----------------------------------------------------------------------------
SAAS_BG = (10, 12, 18)             # #0A0C12 sleek product keynote canvas
SAAS_CARD = (20, 23, 33)           # #141721 Bento card surface
SAAS_BORDER = (46, 52, 68)         # #2E3444 crisp structural hairline
ACID_LIME = (184, 239, 67)         # #B8EF43 keynote lime primary highlight
SAAS_CYAN = (34, 211, 238)         # #22D3EE secondary glow
SAAS_WHITE = (248, 250, 252)       # #F8FAFC pure display ink
SAAS_MUTED = (148, 163, 184)       # #94A3B8 subtitle ink


def build_saas_storyboard(
    title: str,
    script_text: str,
    duration: float,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Plans 7-10 crisp UI/Bento keynote motion beats for the SaaS Launch aesthetic."""
    ctx = _extract_story_context(title, script_text)
    ctx["hero_plate"] = hybrid_art_engine.generate_hero_plate(title or ctx.get("hero_tag", ""), visual_style="saas_launch")

    raw_sentences = [s.strip() for s in re.split(r"[.!?।]+", script_text or "") if len(s.strip()) > 3]
    if not raw_sentences:
        raw_sentences = [
            title or "Meet the fastest architecture release of the year.",
            "Every bottleneck drops out when intelligent routing replaces brute force.",
            "Compare real latency side by side on standard benchmarks.",
            "Ship faster and lock down production today.",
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

    target_scenes = max(7, min(10, int(round(max(20.0, duration) / 3.7))))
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

    scene_cycle = [
        "hero_bento",
        "metrics_velocity",
        "feature_toggle",
        "split_code_preview",
        "architecture_stack",
        "benchmark_race",
        "hero_bento",
        "metrics_velocity",
        "split_code_preview",
        "launch_cta",
    ]
    total_chars = sum(max(8, len(b)) for b in beats_text)
    timeline: List[Dict[str, Any]] = []
    cur_t = 0.0
    n_beats = len(beats_text)
    metrics = ctx.get("metrics") or [("SPEED", 10.0), ("COST", 5.0), ("UPTIME", 99.9)]

    for idx, btext in enumerate(beats_text):
        if idx == n_beats - 1:
            end_t = round(duration, 3)
            scene_name = "launch_cta"
        else:
            frac = max(8, len(btext)) / float(total_chars)
            seg_dur = max(2.6, duration * frac)
            end_t = min(round(duration - 2.4, 3), round(cur_t + seg_dur, 3))
            scene_name = scene_cycle[idx % (len(scene_cycle) - 1)]
            if idx == 0:
                scene_name = "hero_bento"
            elif timeline and scene_name == timeline[-1]["scene"]:
                scene_name = scene_cycle[(idx + 1) % (len(scene_cycle) - 1)]

        hl_words, accent_idx = _extract_beat_headline(btext, title)
        m_lbl, m_val = metrics[idx % len(metrics)]
        timeline.append({
            "index": idx,
            "start": round(cur_t, 3),
            "end": max(round(cur_t + 0.5, 3), end_t),
            "scene": scene_name,
            "text": btext,
            "headline_words": hl_words,
            "accent_idx": accent_idx,
            "metric_label": m_lbl,
            "metric_val": float(m_val),
        })
        cur_t = timeline[-1]["end"]

    if timeline:
        timeline[-1]["end"] = round(duration, 3)

    return timeline, ctx


def _draw_cursor(d: ImageDraw.Draw, x: int, y: int, clicking: bool = False) -> None:
    """Draws a crisp SaaS keynote pointer arrow with optional click halo."""
    if clicking:
        d.ellipse([x - 20, y - 20, x + 20, y + 20], outline=ACID_LIME, width=3)
    poly = [(x, y), (x, y + 34), (x + 10, y + 26), (x + 24, y + 28)]
    d.polygon(poly, fill=SAAS_WHITE, outline=SAAS_BG)


def render_saas_launch_frame(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
    suppress_first_headline: bool = True,
) -> Image.Image:
    """Renders one 1080x1920 SaaS Product Launch frame at timestamp `t`."""
    fonts = load_studio_fonts()
    beat = timeline[-1]
    for b in timeline:
        if b["start"] <= t < b["end"]:
            beat = b
            break

    beat_dur = max(0.5, beat["end"] - beat["start"])
    local_t = max(0.0, t - beat["start"])
    p = clamp01(local_t / beat_dur)
    scene = beat.get("scene", "hero_bento")

    img = get_dark_studio_backdrop(SAAS_BG, ACID_LIME, SAAS_CYAN, grid_alpha=0.05, seed=77).copy()
    d = ImageDraw.Draw(img)
    cx, cy = WIDTH // 2, 835
    brand = (CHANNEL_NAME or "THE SPY").upper()

    # Clean Keynote Masthead
    d.rectangle([0, 0, WIDTH, 122], fill=SAAS_BG)
    d.line([(54, 44), (WIDTH - 54, 44)], fill=SAAS_BORDER, width=1)
    d.line([(54, 114), (WIDTH - 54, 114)], fill=SAAS_BORDER, width=1)
    d.rounded_rectangle([54, 56, 376, 102], radius=12, fill=ACID_LIME)
    d.text((74, 67), f"{brand} // RELEASE", fill=SAAS_BG, font=fonts["mono_sm"])
    d.text((404, 67), ctx.get("hero_tag", "V2 LAUNCH")[:18], fill=SAAS_CYAN, font=fonts["mono_sm"])
    d.text((WIDTH - 210, 67), f"SLIDE {beat['index'] + 1:02d}/{len(timeline):02d}", fill=SAAS_WHITE, font=fonts["mono_sm"])
    bar_w = int((WIDTH - 108) * clamp01(t / max(0.5, duration)))
    d.line([(54, 118), (54 + bar_w, 118)], fill=ACID_LIME, width=4)

    # Bottom safe folio
    d.rectangle([0, HEIGHT - 88, WIDTH, HEIGHT], fill=SAAS_BG)
    d.line([(54, HEIGHT - 84), (WIDTH - 54, HEIGHT - 84)], fill=SAAS_BORDER, width=1)
    d.text((54, HEIGHT - 66), "KEYNOTE MOTION EDITION", fill=SAAS_MUTED, font=fonts["mono_sm"])
    d.text((WIDTH - 210, HEIGHT - 66), f"T+{t:04.1f}S", fill=SAAS_MUTED, font=fonts["mono_sm"])

    if not (suppress_first_headline and beat["index"] == 0 and t < 3.6):
        slide_y = int((1.0 - ease_out_cubic(min(1.0, p * 3.5))) * 18)
        words = beat["headline_words"]
        accent_idx = beat["accent_idx"]
        font = fonts["sans_xl"]
        max_w = WIDTH - 140
        lines: List[List[Tuple[str, bool]]] = [[]]
        lws: List[int] = [0]
        for i, w in enumerate(words):
            is_hi = (i == accent_idx)
            ww = d.textlength(w + " ", font=font)
            if lws[-1] + ww > max_w and len(lines) < 2 and lines[-1]:
                lines.append([(w, is_hi)])
                lws.append(int(ww))
            else:
                lines[-1].append((w, is_hi))
                lws[-1] += int(ww)

        y = 148 if len(lines) == 2 else 184
        for line in lines:
            tw = int(sum(d.textlength(w + " ", font=font) for w, _ in line))
            x = (WIDTH - tw) // 2
            for w, is_hi in line:
                col = ACID_LIME if is_hi else SAAS_WHITE
                d.text((x, y + slide_y), w, fill=col, font=font)
                x += int(d.textlength(w + " ", font=font))
            y += 78

    plate_img = load_rounded_art_plate(ctx.get("hero_plate"), size=(400, 400))

    if scene == "hero_bento":
        scale_p = ease_out_back(min(1.0, p * 1.6))
        cw, ch = int(860 * (0.90 + 0.10 * scale_p)), 520
        x0, y0 = cx - cw // 2, cy - ch // 2
        d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=28, fill=SAAS_CARD, outline=ACID_LIME, width=3)
        d.rounded_rectangle([x0 + 44, y0 + 44, x0 + 280, y0 + 92], radius=14, fill=(30, 46, 22), outline=ACID_LIME, width=2)
        d.text((x0 + 68, y0 + 58), "LIVE RELEASE", fill=ACID_LIME, font=fonts["mono_sm"])
        if plate_img is not None:
            img.paste(plate_img.resize((220, 220)), (x0 + cw - 270, y0 + 135), plate_img.resize((220, 220)))
            d = ImageDraw.Draw(img)
        d.text((x0 + 44, y0 + 145), ctx.get("hero_tag", "NEXT GEN")[:15], fill=SAAS_WHITE, font=fonts["sans_xl"])
        d.text((x0 + 44, y0 + 235), beat["metric_label"][:18], fill=SAAS_CYAN, font=fonts["mono_lg"])
        d.rounded_rectangle([x0 + 44, y0 + 365, x0 + 340, y0 + 440], radius=16, fill=ACID_LIME)
        d.text((x0 + 78, y0 + 388), "DEPLOY NOW  →", fill=SAAS_BG, font=fonts["mono_md"])
        cur_x = int(x0 + 580 - 340 * ease_in_out(min(1.0, p * 1.5)))
        cur_y = int(y0 + 260 + 140 * ease_in_out(min(1.0, p * 1.5)))
        _draw_cursor(d, cur_x, cur_y, clicking=(p > 0.65))

    elif scene == "metrics_velocity":
        metrics = (ctx.get("metrics") or [("SPEED", 10.0), ("COST", 5.0), ("SCORE", 97.0)])[:3]
        max_v = max(1.0, max(v for _, v in metrics))
        for i, (mlbl, mval) in enumerate(metrics):
            card_y = cy - 270 + i * 195
            slide_x = int((1.0 - ease_out_cubic(clamp01(p * 2.4 - i * 0.18))) * 90)
            d.rounded_rectangle([90 + slide_x, card_y, WIDTH - 90 + slide_x, card_y + 165], radius=22, fill=SAAS_CARD, outline=SAAS_BORDER, width=2)
            cur_v = mval * ease_out_cubic(min(1.0, p * 1.6))
            d.text((130 + slide_x, card_y + 28), mlbl, fill=SAAS_MUTED, font=fonts["mono_md"])
            d.text((130 + slide_x, card_y + 74), f"{cur_v:,.0f}" if cur_v >= 10 else f"{cur_v:.1f}", fill=ACID_LIME if i == 0 else SAAS_CYAN, font=fonts["mono_xl"])
            # Progress pill on right side
            d.rounded_rectangle([460 + slide_x, card_y + 90, WIDTH - 140 + slide_x, card_y + 118], radius=12, fill=(32, 38, 52))
            bw = int((WIDTH - 600) * (mval / max_v) * ease_out_cubic(min(1.0, p * 1.6)))
            if bw > 10:
                d.rounded_rectangle([460 + slide_x, card_y + 90, 460 + bw + slide_x, card_y + 118], radius=12, fill=ACID_LIME if i == 0 else SAAS_CYAN)

    elif scene == "feature_toggle":
        active = (p >= 0.45)
        tp = ease_out_cubic(clamp01((p - 0.35) / 0.25)) if p >= 0.35 else 0.0
        d.rounded_rectangle([120, cy - 230, WIDTH - 120, cy + 230], radius=30, fill=SAAS_CARD, outline=ACID_LIME if active else SAAS_BORDER, width=3)
        d.text((cx - 240, cy - 165), "LEGACY ENGINE" if not active else "AUTONOMOUS ENGINE ACTIVE", fill=ACID_LIME if active else SAAS_MUTED, font=fonts["mono_lg"])
        # Big animated toggle track
        tx0, ty0, tx1, ty1 = cx - 190, cy - 55, cx + 190, cy + 95
        track_col = ACID_LIME if active else (46, 52, 68)
        d.rounded_rectangle([tx0, ty0, tx1, ty1], radius=75, fill=track_col)
        knob_x = int(tx0 + 18 + (tx1 - tx0 - 150) * tp)
        d.ellipse([knob_x, ty0 + 16, knob_x + 118, ty1 - 16], fill=SAAS_WHITE)
        _draw_cursor(d, int(cx - 100 + 210 * tp), cy + 40, clicking=(0.40 <= p <= 0.62))

    elif scene == "split_code_preview":
        d.rounded_rectangle([90, cy - 260, WIDTH - 90, cy + 240], radius=24, fill=(14, 17, 26), outline=SAAS_CYAN, width=2)
        for ci, ccol in enumerate([(239, 68, 68), (245, 158, 11), (184, 239, 67)]):
            d.ellipse([126 + ci * 28, cy - 228, 144 + ci * 28, cy - 210], fill=ccol)
        lines = [
            f"> init workflow --target \"{ctx.get('hero_tag', 'CORE')[:16]}\"",
            f"> benchmark {beat['metric_label']} ... [VERIFIED]",
            f"> routing {ctx.get('origin_label', 'INPUT')} -> {ctx.get('dest_label', 'OUT')}",
            "> telemetry_lock: 30 FPS // -14.0 LUFS",
            "> READY FOR DEPLOYMENT [100%]",
        ]
        rev = max(1, min(len(lines), int(p * (len(lines) + 1.5))))
        for li, ltxt in enumerate(lines[:rev]):
            col = ACID_LIME if li == rev - 1 else SAAS_WHITE
            d.text((130, cy - 150 + li * 72), ltxt[:44], fill=col, font=fonts["mono_md"])

    elif scene == "architecture_stack":
        tiers = [
            ("03 // INTERFACE", SAAS_CYAN, cy - 210),
            ("02 // ORCHESTRATOR", ACID_LIME, cy - 20),
            ("01 // MEDIA ENGINE", SAAS_WHITE, cy + 170),
        ]
        for ti, (tlbl, tcol, ty) in enumerate(tiers):
            pop = ease_out_back(clamp01(p * 2.2 - (2 - ti) * 0.20))
            if pop > 0.05:
                d.rounded_rectangle([140, ty - 70, WIDTH - 140, ty + 70], radius=22, fill=SAAS_CARD, outline=tcol, width=3)
                d.text((185, ty - 24), tlbl, fill=tcol, font=fonts["mono_lg"])

    elif scene == "benchmark_race":
        d.rounded_rectangle([90, cy - 220, WIDTH - 90, cy + 220], radius=26, fill=SAAS_CARD, outline=SAAS_BORDER, width=2)
        d.text((140, cy - 165), "LEGACY TIMELINE WORKFLOW", fill=SAAS_MUTED, font=fonts["mono_md"])
        d.rounded_rectangle([140, cy - 105, WIDTH - 140, cy - 50], radius=14, fill=(32, 36, 48))
        d.rounded_rectangle([140, cy - 105, 140 + int(240 * ease_out_cubic(min(1.0, p * 1.4))), cy - 50], radius=14, fill=(100, 116, 139))

        d.text((140, cy + 20), f"AUTONOMOUS WORKFLOW ({beat['metric_label']})", fill=ACID_LIME, font=fonts["mono_md"])
        d.rounded_rectangle([140, cy + 80, WIDTH - 140, cy + 145], radius=14, fill=(32, 36, 48))
        bw = int((WIDTH - 280) * ease_out_cubic(min(1.0, p * 1.6)))
        if bw > 14:
            d.rounded_rectangle([140, cy + 80, 140 + bw, cy + 145], radius=14, fill=ACID_LIME)

    else:  # launch_cta
        d.rounded_rectangle([140, cy - 220, WIDTH - 140, cy + 160], radius=30, fill=SAAS_CARD, outline=ACID_LIME, width=4)
        d.text((220, cy - 130), ctx.get("hero_tag", "SAAS LAUNCH")[:16], fill=ACID_LIME, font=fonts["sans_xl"])
        d.text((220, cy - 25), "NO TIMELINES. NO KEYFRAMES.", fill=SAAS_WHITE, font=fonts["mono_lg"])
        d.rounded_rectangle([220, cy + 50, WIDTH - 220, cy + 120], radius=16, fill=ACID_LIME)
        d.text((285, cy + 72), f"FOLLOW @{(CHANNEL_NAME or 'THE SPY').upper()}", fill=SAAS_BG, font=fonts["mono_md"])

    return img


def render_scene_frame_safe(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
) -> Image.Image:
    return render_saas_launch_frame(t, duration, timeline, ctx, suppress_first_headline=True)


def generate_saas_launch_video(
    duration: float,
    output_path: str,
    ffmpeg_bin: str,
    title: str = "",
    script_text: Optional[str] = None,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> List[Dict[str, Any]]:
    timeline, ctx = build_saas_storyboard(title, script_text or "", duration, word_timings=word_timings, job_id=job_id)
    fps = get_render_fps()
    encode_frames_ffmpeg(
        duration=duration,
        fps=fps,
        render_fn=lambda ts: render_scene_frame_safe(ts, duration, timeline, ctx),
        output_path=output_path,
        ffmpeg_bin=ffmpeg_bin,
    )
    return timeline
