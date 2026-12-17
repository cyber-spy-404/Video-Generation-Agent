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
# ZACK D. 3D X-RAY LIGHTING RIG PALETTE
# -----------------------------------------------------------------------------
STUDIO_BG = (6, 10, 18)           # #060A12 dark 3D studio stage
COLD_RIM = (56, 189, 248)          # #38BDF8 cold electric blue rim/backlight
XRAY_CYAN = (34, 211, 238)         # #22D3EE glowing X-ray laser plane
WARM_KEY = (245, 158, 11)          # #F59E0B warm studio key contrast
ALERT_CORAL = (244, 63, 94)        # #F43F5E critical overload pulse
SHELL_METAL = (51, 65, 85)         # #334155 specular outer shell steel
SHELL_SPECULAR = (148, 163, 184)   # #94A3B8 clearcoat specular highlight band
CARD_GLASS = (13, 21, 36)          # #0D1524 HUD panel fill
TEXT_WHITE = (248, 250, 252)       # #F8FAFC sharp headline white
TEXT_MUTED = (148, 163, 184)       # #94A3B8 secondary telemetry ink


def build_zack_storyboard(
    title: str,
    script_text: str,
    duration: float,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Plans 7-11 tight Zack D.-style 3D cutaway & X-ray reveal beats, syncing climax reveal
    timing with narrative pivots.
    """
    ctx = _extract_story_context(title, script_text)
    ctx["hero_plate"] = hybrid_art_engine.generate_hero_plate(title or ctx.get("hero_tag", ""), visual_style="zack_3d")

    raw_sentences = [s.strip() for s in re.split(r"[.!?।]+", script_text or "") if len(s.strip()) > 3]
    if not raw_sentences:
        raw_sentences = [
            title or "Inside the hidden layer almost nobody ever sees.",
            "Look past the outer casing straight into the core.",
            "Under extreme pressure one internal signal flips everything.",
            "Now you see exactly why the system transforms instantly.",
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

    target_scenes = max(7, min(11, int(round(max(20.0, duration) / 3.5))))
    while len(beats_text) < target_scenes:
        longest_idx = max(range(len(beats_text)), key=lambda i: len(beats_text[i].split()))
        wds = beats_text[longest_idx].split()
        if len(wds) < 4:
            break
        mid = len(wds) // 2
        beats_text[longest_idx:longest_idx + 1] = [" ".join(wds[:mid]), " ".join(wds[mid:])]

    if len(beats_text) > 11:
        merged: List[str] = []
        step = len(beats_text) / 11.0
        for i in range(11):
            a = int(round(i * step))
            b = int(round((i + 1) * step))
            merged.append(" ".join(beats_text[a:b]))
        beats_text = [m for m in merged if m.strip()]

    scene_cycle = [
        "xray_cross_section",
        "peel_cutaway",
        "energy_conduit",
        "hud_anatomy",
        "pressure_chamber",
        "climax_overload",
        "xray_cross_section",
        "peel_cutaway",
        "pressure_chamber",
        "climax_overload",
        "lockdown_finale",
    ]
    total_chars = sum(max(8, len(b)) for b in beats_text)
    timeline: List[Dict[str, Any]] = []
    cur_t = 0.0
    n_beats = len(beats_text)
    metrics = ctx.get("metrics") or [("CORE LOAD", 92.0), ("LATENCY", 14.0), ("YIELD", 100.0)]

    for idx, btext in enumerate(beats_text):
        if idx == n_beats - 1:
            end_t = round(duration, 3)
            scene_name = "lockdown_finale"
        else:
            frac = max(8, len(btext)) / float(total_chars)
            seg_dur = max(2.5, duration * frac)
            end_t = min(round(duration - 2.4, 3), round(cur_t + seg_dur, 3))
            scene_name = scene_cycle[idx % (len(scene_cycle) - 1)]
            if idx == 0:
                scene_name = "xray_cross_section"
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


def _draw_3d_shaded_cylinder(
    d: ImageDraw.Draw,
    box: Tuple[int, int, int, int],
    shell_rgb: Tuple[int, int, int] = SHELL_METAL,
    rim_left: Tuple[int, int, int] = COLD_RIM,
    rim_right: Tuple[int, int, int] = WARM_KEY,
    cutaway_frac: float = 0.0,
) -> None:
    """Draws a multi-pass studio-lit 3D metallic cylinder with specular band & optional laser cutaway."""
    x0, y0, x1, y1 = box
    w = max(20, x1 - x0)
    cols = 28
    for i in range(cols):
        f0 = i / float(cols)
        f1 = (i + 1) / float(cols)
        sx0 = int(x0 + w * f0)
        sx1 = int(x0 + w * f1) + 1
        # Cylindrical Lambertian diffuse + specular gloss at 0.34 + dual rim highlights
        base_shade = 0.35 + 0.45 * math.sin(f0 * math.pi)
        spec = math.exp(-((f0 - 0.34) / 0.08) ** 2) * 0.55
        r_rim = max(0.0, 1.0 - f0 / 0.14) * 0.65
        l_rim = max(0.0, (f0 - 0.86) / 0.14) * 0.55

        cr = int(min(255, shell_rgb[0] * base_shade + 210 * spec + rim_left[0] * r_rim + rim_right[0] * l_rim))
        cg = int(min(255, shell_rgb[1] * base_shade + 225 * spec + rim_left[1] * r_rim + rim_right[1] * l_rim))
        cb = int(min(255, shell_rgb[2] * base_shade + 255 * spec + rim_left[2] * r_rim + rim_right[2] * l_rim))
        d.rectangle([sx0, y0, sx1, y1], fill=(cr, cg, cb))

    # Top & bottom elliptical caps
    d.ellipse([x0, y0 - 22, x1, y0 + 22], fill=(74, 92, 118), outline=rim_left, width=2)
    d.arc([x0, y1 - 22, x1, y1 + 22], start=0, end=180, fill=rim_left, width=3)

    # Active cutaway window revealing hollow dark interior chamber
    if cutaway_frac > 0.05:
        cut_h = int((y1 - y0 - 50) * clamp01(cutaway_frac))
        cx0 = x0 + int(w * 0.18)
        cx1 = x1 - int(w * 0.18)
        cy0 = y0 + 26
        cy1 = cy0 + max(18, cut_h)
        d.rounded_rectangle([cx0, cy0, cx1, cy1], radius=14, fill=(8, 14, 26), outline=XRAY_CYAN, width=3)
        # Glowing laser slice bar at the bottom cut seam
        d.line([(cx0 - 16, cy1), (cx1 + 16, cy1)], fill=XRAY_CYAN, width=5)


def _draw_live_hud_counter(
    d: ImageDraw.Draw,
    x: int,
    y: int,
    label: str,
    target_val: float,
    p: float,
    fonts: Dict[str, Any],
    accent: Tuple[int, int, int] = XRAY_CYAN,
) -> None:
    """Draws a sharp tabular numeric telemetry HUD badge ticking smoothly from 0 -> target_val."""
    cur_v = target_val * ease_out_cubic(min(1.0, p * 1.45))
    num_str = f"{cur_v:,.0f}" if target_val >= 10 else f"{cur_v:.1f}"
    d.rounded_rectangle([x, y, x + 310, y + 124], radius=16, fill=CARD_GLASS, outline=accent, width=2)
    d.text((x + 20, y + 16), label[:16], fill=TEXT_MUTED, font=fonts["mono_sm"])
    d.text((x + 20, y + 48), num_str, fill=accent, font=fonts["mono_xl"])


def _draw_zack_masthead_and_headline(
    d: ImageDraw.Draw,
    beat: Dict[str, Any],
    total_beats: int,
    t: float,
    duration: float,
    ctx: Dict[str, Any],
    fonts: Dict[str, Any],
    suppress_first_headline: bool,
) -> None:
    brand = (CHANNEL_NAME or "THE SPY").upper()
    d.rectangle([0, 0, WIDTH, 122], fill=STUDIO_BG)
    d.line([(54, 44), (WIDTH - 54, 44)], fill=(30, 41, 59), width=2)
    d.line([(54, 114), (WIDTH - 54, 114)], fill=(30, 41, 59), width=2)

    d.rounded_rectangle([54, 56, 396, 102], radius=8, fill=(14, 24, 42), outline=COLD_RIM, width=2)
    d.text((70, 67), f"{brand} // 3D X-RAY", fill=XRAY_CYAN, font=fonts["mono_sm"])
    d.text((422, 67), ctx.get("hero_tag", "CUTAWAY LAB")[:18], fill=WARM_KEY, font=fonts["mono_sm"])
    d.text((WIDTH - 220, 67), f"SCAN {beat['index'] + 1:02d}/{total_beats:02d}", fill=TEXT_WHITE, font=fonts["mono_sm"])

    bar_w = int((WIDTH - 108) * clamp01(t / max(0.5, duration)))
    d.line([(54, 118), (54 + bar_w, 118)], fill=XRAY_CYAN, width=4)

    # Bottom safe folio
    d.rectangle([0, HEIGHT - 88, WIDTH, HEIGHT], fill=STUDIO_BG)
    d.line([(54, HEIGHT - 84), (WIDTH - 54, HEIGHT - 84)], fill=(30, 41, 59), width=1)
    d.text((54, HEIGHT - 66), "3D X-RAY STUDIO EDITION", fill=TEXT_MUTED, font=fonts["mono_sm"])
    d.text((WIDTH - 210, HEIGHT - 66), f"T+{t:04.1f}S", fill=TEXT_MUTED, font=fonts["mono_sm"])

    if not (suppress_first_headline and beat["index"] == 0 and t < 3.6):
        beat_dur = max(0.5, beat["end"] - beat["start"])
        local_p = clamp01((t - beat["start"]) / beat_dur)
        slide_y = int((1.0 - ease_out_cubic(min(1.0, local_p * 3.5))) * 18)
        words = beat["headline_words"]
        accent_idx = beat["accent_idx"]
        font = fonts["display_xl"]
        max_w = WIDTH - 130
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
                col = XRAY_CYAN if is_hi else TEXT_WHITE
                d.text((x + 3, y + slide_y + 3), w, fill=(0, 0, 0), font=font)
                d.text((x, y + slide_y), w, fill=col, font=font)
                x += int(d.textlength(w + " ", font=font))
            y += 88


def render_zack_3d_frame(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
    suppress_first_headline: bool = True,
) -> Image.Image:
    """Renders one 1080x1920 3D X-Ray studio frame at timestamp `t`."""
    fonts = load_studio_fonts()
    beat = timeline[-1]
    for b in timeline:
        if b["start"] <= t < b["end"]:
            beat = b
            break

    beat_dur = max(0.5, beat["end"] - beat["start"])
    local_t = max(0.0, t - beat["start"])
    p = clamp01(local_t / beat_dur)
    scene = beat.get("scene", "xray_cross_section")

    img = get_dark_studio_backdrop(STUDIO_BG, COLD_RIM, WARM_KEY, grid_alpha=0.07, seed=41).copy()
    d = ImageDraw.Draw(img)
    cx, cy = WIDTH // 2, 825

    # Camera dolly push-in subtle zoom pulse
    zoom_off = int(16.0 * ease_out_cubic(p))
    plate_img = load_rounded_art_plate(ctx.get("hero_plate"), size=(460, 460))

    if scene == "xray_cross_section":
        cut_p = ease_out_cubic(min(1.0, p * 1.4))
        _draw_3d_shaded_cylinder(d, (cx - 170 - zoom_off // 2, cy - 310, cx + 170 + zoom_off // 2, cy + 270), cutaway_frac=cut_p)
        # Animated internal packets / core stack inside cutaway chamber
        if cut_p > 0.25:
            for layer_i in range(4):
                ly = cy - 230 + layer_i * 92
                if ly < cy - 260 + int(480 * cut_p):
                    pulse = int(40 + 40 * math.sin(t * 7.0 + layer_i))
                    col = WARM_KEY if layer_i == 1 else XRAY_CYAN
                    d.rounded_rectangle([cx - 88, ly, cx + 88, ly + 56], radius=10, fill=(18, 34, 58), outline=col, width=2)
                    d.ellipse([cx - 12, ly + 16, cx + 12, ly + 40], fill=(min(255, col[0] + pulse), min(255, col[1]), col[2]))
        _draw_live_hud_counter(d, 72, 1060, beat["metric_label"], beat["metric_val"], p, fonts, XRAY_CYAN)
        _draw_live_hud_counter(d, WIDTH - 382, 1060, "DEPTH SCAN %", 100.0, p, fonts, WARM_KEY)

    elif scene == "peel_cutaway":
        spread = int(190 * ease_out_back(min(1.0, p * 1.5)))
        # Inner core glow + optional hybrid AI hero plate
        for r_glow in (220, 175, 130):
            d.ellipse([cx - r_glow, cy - r_glow, cx + r_glow, cy + r_glow], outline=COLD_RIM if r_glow > 150 else WARM_KEY, width=3)
        if plate_img is not None:
            img.paste(plate_img, (cx - 230, cy - 230), plate_img)
            d = ImageDraw.Draw(img)
        else:
            core_tag = ctx.get("hero_tag", "CORE")[:15]
            d.rounded_rectangle([cx - 165, cy - 150, cx + 165, cy + 150], radius=26, fill=(16, 28, 48), outline=XRAY_CYAN, width=4)
            tw = int(d.textlength(core_tag, font=fonts["mono_md"]))
            d.text((cx - tw // 2, cy - 14), core_tag, fill=WARM_KEY, font=fonts["mono_md"])

        # Left & right 3D outer armor shells peeling open smoothly
        d.rounded_rectangle([cx - 165 - spread, cy - 235, cx - 8 - spread, cy + 235], radius=18, fill=SHELL_METAL, outline=COLD_RIM, width=3)
        d.rounded_rectangle([cx + 8 + spread, cy - 235, cx + 165 + spread, cy + 235], radius=18, fill=SHELL_METAL, outline=WARM_KEY, width=3)
        d.text((76, 1120), f"LAYER EXPOSED // {ctx.get('dest_label', 'CORE')}", fill=XRAY_CYAN, font=fonts["mono_md"])

    elif scene == "energy_conduit":
        # 3D illuminated pipeline connecting source node -> target node with traveling payload pulse
        y_pipe = cy - 40
        d.rounded_rectangle([120, y_pipe - 48, WIDTH - 120, y_pipe + 48], radius=48, fill=(22, 34, 54), outline=COLD_RIM, width=3)
        d.line([(150, y_pipe - 26), (WIDTH - 150, y_pipe - 26)], fill=SHELL_SPECULAR, width=4)
        orb_x = int(180 + (WIDTH - 360) * ease_in_out(p))
        for gr, col in [(52, WARM_KEY), (34, ALERT_CORAL), (18, TEXT_WHITE)]:
            d.ellipse([orb_x - gr, y_pipe - gr, orb_x + gr, y_pipe + gr], fill=col)
        d.rounded_rectangle([72, cy + 120, 440, cy + 230], radius=16, fill=CARD_GLASS, outline=COLD_RIM, width=2)
        d.text((96, cy + 146), "ORIGIN", fill=TEXT_MUTED, font=fonts["mono_sm"])
        d.text((96, cy + 178), ctx.get("origin_label", "SOURCE")[:18], fill=TEXT_WHITE, font=fonts["mono_md"])
        d.rounded_rectangle([WIDTH - 440, cy + 120, WIDTH - 72, cy + 230], radius=16, fill=CARD_GLASS, outline=WARM_KEY, width=2)
        d.text((WIDTH - 416, cy + 146), "TARGET", fill=TEXT_MUTED, font=fonts["mono_sm"])
        d.text((WIDTH - 416, cy + 178), ctx.get("dest_label", "CORE")[:18], fill=WARM_KEY, font=fonts["mono_md"])

    elif scene == "hud_anatomy":
        # Rotating X-ray schematic cube / reticle with oscilloscope trace
        spin = t * 1.15
        r_hex = 210 + zoom_off // 2
        pts = [(int(cx + math.cos(spin + k * math.pi / 3.0) * r_hex), int(cy - 60 + math.sin(spin + k * math.pi / 3.0) * r_hex * 0.72)) for k in range(6)]
        d.polygon(pts, outline=XRAY_CYAN, width=4)
        for px, py in pts:
            d.line([(cx, cy - 60), (px, py)], fill=(45, 110, 155), width=2)
            d.ellipse([px - 8, py - 8, px + 8, py + 8], fill=WARM_KEY)
        # Live signal oscilloscope at bottom of stage
        wave_pts = []
        for wi in range(44):
            wx = 110 + wi * 20
            wy = cy + 230 + int(math.sin(wi * 0.45 + t * 10.0) * 38.0 * math.sin(wi / 44.0 * math.pi))
            wave_pts.append((wx, wy))
        if len(wave_pts) >= 2:
            d.line(wave_pts, fill=XRAY_CYAN, width=4, joint="curve")
        _draw_live_hud_counter(d, cx - 155, cy + 310, beat["metric_label"], beat["metric_val"], p, fonts, WARM_KEY)

    elif scene == "pressure_chamber":
        # Shaded cylindrical gauge rising dynamically to threshold
        gx0, gy0, gx1, gy1 = cx - 125, cy - 300, cx + 125, cy + 240
        d.rounded_rectangle([gx0, gy0, gx1, gy1], radius=40, fill=(14, 22, 38), outline=COLD_RIM, width=4)
        fill_p = ease_out_cubic(min(1.0, p * 1.35))
        fh = int((gy1 - gy0 - 24) * fill_p)
        fill_col = ALERT_CORAL if fill_p > 0.75 else WARM_KEY
        if fh > 14:
            d.rounded_rectangle([gx0 + 14, gy1 - 12 - fh, gx1 - 14, gy1 - 12], radius=28, fill=fill_col)
        # Glass specular streak
        d.line([(gx0 + 34, gy0 + 36), (gx0 + 34, gy1 - 36)], fill=(195, 225, 255), width=6)
        _draw_live_hud_counter(d, cx + 165, cy - 60, "INTENSITY %", 100.0, p, fonts, fill_col)

    elif scene == "climax_overload":
        # Shockwave impact rings expanding right after hard silence!
        for k in range(3):
            rp = (p + k * 0.25) % 1.0
            rad = int(60 + 340 * rp)
            col = ALERT_CORAL if k == 0 else (XRAY_CYAN if k == 1 else WARM_KEY)
            d.ellipse([cx - rad, cy - 40 - rad, cx + rad, cy - 40 + rad], outline=col, width=5)
        badge_w = int(620 * ease_out_back(min(1.0, p * 2.0)))
        if badge_w > 60:
            d.rounded_rectangle([cx - badge_w // 2, cy - 110, cx + badge_w // 2, cy + 30], radius=22, fill=(26, 12, 20), outline=ALERT_CORAL, width=4)
            d.text((cx - 210, cy - 72), beat["metric_label"][:14], fill=TEXT_WHITE, font=fonts["sans_xl"])

    else:  # lockdown_finale
        d.rounded_rectangle([cx - 260, cy - 220, cx + 260, cy + 160], radius=32, fill=CARD_GLASS, outline=XRAY_CYAN, width=4)
        d.text((cx - 190, cy - 150), ctx.get("hero_tag", "VERIFIED")[:16], fill=XRAY_CYAN, font=fonts["mono_lg"])
        for mi, (mlbl, mval) in enumerate((ctx.get("metrics") or [])[:3]):
            yy = cy - 70 + mi * 68
            d.rounded_rectangle([cx - 215, yy, cx + 215, yy + 48], radius=12, fill=(20, 32, 54))
            d.text((cx - 190, yy + 10), mlbl, fill=TEXT_WHITE, font=fonts["mono_md"])
        d.text((cx - 180, cy + 210), f"FOLLOW @{(CHANNEL_NAME or 'THE SPY').upper()}", fill=WARM_KEY, font=fonts["mono_md"])

    d = ImageDraw.Draw(img)
    _draw_zack_masthead_and_headline(d, beat, len(timeline), t, duration, ctx, fonts, suppress_first_headline)
    return img


def render_scene_frame_safe(
    t: float,
    duration: float,
    timeline: List[Dict[str, Any]],
    ctx: Dict[str, Any],
) -> Image.Image:
    return render_zack_3d_frame(t, duration, timeline, ctx, suppress_first_headline=True)


def generate_zack_3d_video(
    duration: float,
    output_path: str,
    ffmpeg_bin: str,
    title: str = "",
    script_text: Optional[str] = None,
    word_timings: Optional[List[Dict[str, Any]]] = None,
    job_id: int = 1,
) -> List[Dict[str, Any]]:
    timeline, ctx = build_zack_storyboard(title, script_text or "", duration, word_timings=word_timings, job_id=job_id)
    fps = get_render_fps()
    encode_frames_ffmpeg(
        duration=duration,
        fps=fps,
        render_fn=lambda ts: render_scene_frame_safe(ts, duration, timeline, ctx),
        output_path=output_path,
        ffmpeg_bin=ffmpeg_bin,
    )
    return timeline
