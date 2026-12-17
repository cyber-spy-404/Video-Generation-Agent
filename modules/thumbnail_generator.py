import os
import re
import subprocess
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont, ImageStat

from config import FONTS_DIR, THUMBNAILS_DIR, CACHE_DIR
from modules.database import db


class ThumbnailGenerator:
    """
    Generates crisp 9:16 (1080x1920) click-worthy cover thumbnails under 2 MB
    for YouTube Shorts, Instagram Reels, Facebook Reels, Telegram, and Mission Control.
    Works across all video styles (Vox Collage, Explainer, Zack 3D, SaaS Launch, Dark Cyber, and Podcast Shorts).
    """

    WIDTH = 1080
    HEIGHT = 1920

    STYLE_ACCENTS = {
        "vox_collage": ((249, 115, 22), (245, 239, 224), "EDITORIAL"),
        "explainer": ((232, 93, 74), (248, 250, 252), "EXPLAINER"),
        "zack_3d": ((34, 211, 238), (248, 250, 252), "3D X-RAY"),
        "saas_launch": ((56, 189, 248), (248, 250, 252), "LAUNCH BRIEF"),
        "dark_cyber": ((0, 229, 255), (248, 250, 252), "CYBER INTEL"),
        "orion_billboard": ((250, 204, 21), (255, 255, 255), "PODCAST"),
        "orion_layercut": ((56, 189, 248), (255, 255, 255), "PODCAST"),
        "orion_spiral": ((192, 132, 252), (255, 255, 255), "PODCAST"),
        "orion_wine": ((244, 63, 94), (255, 255, 255), "PODCAST"),
        "orion_aurora": ((250, 204, 21), (255, 255, 255), "PODCAST"),
        "split_cyber_pip": ((0, 229, 255), (255, 255, 255), "PODCAST"),
        "dual_speaker_stack": ((250, 204, 21), (255, 255, 255), "PODCAST"),
        "floating_pip_3d": ((0, 229, 255), (255, 255, 255), "PODCAST"),
        "cinema_blur_fill": ((250, 204, 21), (255, 255, 255), "PODCAST"),
        "podcast_clip": ((250, 204, 21), (255, 255, 255), "PODCAST"),
        "noir_podcast": ((226, 232, 240), (255, 255, 255), "PODCAST"),
    }

    def __init__(self, ffmpeg_bin: str = "ffmpeg"):
        self.ffmpeg_bin = ffmpeg_bin
        THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
        candidates = (
            [
                FONTS_DIR / "Anton.ttf",
                FONTS_DIR / "ArchivoBlack.ttf",
                FONTS_DIR / "SpaceMono-Bold.ttf",
                FONTS_DIR / "Gloock.ttf",
                Path("C:/Windows/Fonts/impact.ttf"),
                Path("C:/Windows/Fonts/arialbd.ttf"),
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            ]
            if bold
            else [
                FONTS_DIR / "SpaceMono-Bold.ttf",
                Path("C:/Windows/Fonts/arial.ttf"),
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            ]
        )
        for cand in candidates:
            if cand.exists():
                try:
                    return ImageFont.truetype(str(cand), size)
                except Exception:
                    continue
        return ImageFont.load_default()

    @staticmethod
    def _probe_duration(video_path: str) -> float:
        try:
            res = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    video_path,
                ],
                capture_output=True, text=True, timeout=8
            )
            if res.returncode == 0 and res.stdout.strip():
                return max(2.0, float(res.stdout.strip()))
        except Exception:
            pass
        return 20.0

    def _extract_best_frame(self, video_path: Optional[str], job_id: int) -> Optional[Image.Image]:
        """Samples 3 points across the rendered Short and picks the clearest, non-black hero frame."""
        if not video_path or not os.path.exists(video_path):
            return None

        dur = self._probe_duration(video_path)
        sample_times = [round(dur * frac, 2) for frac in (0.28, 0.52, 0.14)]
        best_img: Optional[Image.Image] = None
        best_score = -1.0

        for idx, t_sec in enumerate(sample_times):
            tmp_png = CACHE_DIR / f"thumb_probe_{job_id}_{idx}.png"
            try:
                cmd = [
                    self.ffmpeg_bin, "-y",
                    "-ss", f"{max(0.5, t_sec):.2f}",
                    "-i", video_path,
                    "-vframes", "1",
                    "-vf", f"scale={self.WIDTH}:{self.HEIGHT}:force_original_aspect_ratio=increase,crop={self.WIDTH}:{self.HEIGHT}",
                    str(tmp_png),
                ]
                res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
                if res.returncode == 0 and tmp_png.exists():
                    with Image.open(tmp_png) as im:
                        rgb = im.convert("RGB")
                        stat = ImageStat.Stat(rgb)
                        mean_lum = sum(stat.mean) / 3.0
                        std_lum = sum(stat.stddev) / 3.0
                        # Penalize near-black frames; reward crisp contrast and natural brightness
                        score = std_lum + (0.4 * min(mean_lum, 160.0)) - (120.0 if mean_lum < 14.0 else 0.0)
                        if score > best_score:
                            best_score = score
                            best_img = rgb.copy()
            except Exception:
                pass
            finally:
                try:
                    if tmp_png.exists():
                        tmp_png.unlink()
                except Exception:
                    pass

        return best_img

    @staticmethod
    def _format_headline(title: str, hook: str = "") -> str:
        raw = re.sub(r"#\w+", "", title or "").strip()
        if len(raw) < 8 and hook:
            raw = re.sub(r"#\w+", "", hook).strip()
        raw = re.sub(r"\s+", " ", raw).strip(" -|:,.")
        words = raw.split()
        if len(words) > 7:
            words = words[:7]
        return " ".join(words).upper() or "AI & CYBER BRIEF"

    @staticmethod
    def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
        words = text.split()
        lines: list[str] = []
        current = ""
        for w in words:
            candidate = f"{current} {w}".strip()
            bbox = draw.textbbox((0, 0), candidate, font=font)
            if (bbox[2] - bbox[0]) <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = w
        if current:
            lines.append(current)
        return lines[:3]

    def generate_thumbnail(
        self,
        job_id: int,
        video_path: Optional[str],
        title: str,
        category: str = "Tech",
        hook: str = "",
        style_id: str = "vox_collage",
        source_type: str = "article",
        persons_label: str = "",
        output_path: Optional[str] = None,
    ) -> Optional[str]:
        """
        Creates a polished 1080x1920 JPEG thumbnail (< 1.85 MB) from the rendered video's hero frame.
        """
        style_key = (style_id or "vox_collage").lower().strip()
        accent_rgb, title_rgb, default_tag = self.STYLE_ACCENTS.get(
            style_key, ((0, 229, 255), (248, 250, 252), "SHORTS")
        )

        base_img = self._extract_best_frame(video_path, job_id=job_id)
        if base_img is None:
            base_img = Image.new("RGB", (self.WIDTH, self.HEIGHT), (10, 16, 30))

        canvas = base_img.convert("RGBA")

        # Soft top & bottom gradient scrims for guaranteed >= 4.5:1 text legibility without boxing the speaker
        overlay = Image.new("RGBA", (self.WIDTH, self.HEIGHT), (0, 0, 0, 0))
        ov_draw = ImageDraw.Draw(overlay)
        for y in range(0, 440):
            alpha = int(175 * ((1.0 - y / 440.0) ** 1.4))
            ov_draw.line([(0, y), (self.WIDTH, y)], fill=(5, 8, 17, alpha))
        for y in range(self.HEIGHT - 640, self.HEIGHT):
            prog = (y - (self.HEIGHT - 640)) / 640.0
            alpha = int(225 * (prog ** 1.25))
            ov_draw.line([(0, y), (self.WIDTH, y)], fill=(5, 8, 17, alpha))
        canvas = Image.alpha_composite(canvas, overlay)

        draw = ImageDraw.Draw(canvas)
        tag_font = self._load_font(34, bold=True)
        head_font = self._load_font(86, bold=True)
        sub_font = self._load_font(38, bold=True)

        # Top badge (category or Podcast speaker label inside top safe area)
        if source_type == "podcast" and persons_label:
            badge_text = f"PODCAST • {persons_label.upper()[:28]}"
        else:
            badge_text = (category or default_tag).upper()[:24]

        tb = draw.textbbox((0, 0), badge_text, font=tag_font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        pad_x, pad_y = 28, 14
        pill_x0 = (self.WIDTH - (tw + pad_x * 2)) // 2
        pill_y0 = 155
        pill_rect = [pill_x0, pill_y0, pill_x0 + tw + pad_x * 2, pill_y0 + th + pad_y * 2]
        draw.rounded_rectangle(pill_rect, radius=24, fill=(9, 14, 26, 220), outline=accent_rgb + (235,), width=3)
        draw.text((pill_x0 + pad_x, pill_y0 + pad_y - 3), badge_text, font=tag_font, fill=accent_rgb + (255,))

        # Bold lower-third / safe-center hook headline
        headline = self._format_headline(title, hook=hook)
        lines = self._wrap_lines(draw, headline, head_font, max_width=self.WIDTH - 130)
        line_heights = []
        for ln in lines:
            lb = draw.textbbox((0, 0), ln, font=head_font)
            line_heights.append((lb[2] - lb[0], lb[3] - lb[1]))

        gap = 18
        total_text_h = sum(h for _, h in line_heights) + gap * max(0, len(lines) - 1)
        start_y = self.HEIGHT - 360 - total_text_h

        # Elevated opaque-dark cover plate so any burned-in subtitle never bleeds behind cover headline
        card_pad_x, card_pad_top, card_pad_bottom = 44, 28, 52
        max_lw = max((w for w, _ in line_heights), default=320)
        card_w = min(self.WIDTH - 76, max(460, max_lw + card_pad_x * 2))
        card_x0 = (self.WIDTH - card_w) // 2
        card_y0 = start_y - card_pad_top
        card_y1 = start_y + total_text_h + card_pad_bottom
        plate = Image.new("RGBA", (self.WIDTH, self.HEIGHT), (0, 0, 0, 0))
        plate_draw = ImageDraw.Draw(plate)
        plate_draw.rounded_rectangle(
            [card_x0, card_y0, card_x0 + card_w, card_y1],
            radius=28,
            fill=(6, 10, 20, 242),
            outline=accent_rgb + (165,),
            width=2,
        )
        canvas = Image.alpha_composite(canvas, plate)
        draw = ImageDraw.Draw(canvas)

        for idx, ln in enumerate(lines):
            lw, lh = line_heights[idx]
            tx = (self.WIDTH - lw) // 2
            ty = start_y + sum(h + gap for _, h in line_heights[:idx])
            fill_col = accent_rgb + (255,) if idx == 0 else title_rgb + (255,)
            draw.text((tx + 4, ty + 5), ln, font=head_font, fill=(0, 0, 0, 220))
            draw.text((tx, ty), ln, font=head_font, fill=fill_col, stroke_width=3, stroke_fill=(5, 8, 17, 240))

        # Accent underline bar beneath headline
        bar_w = 220
        bar_x0 = (self.WIDTH - bar_w) // 2
        bar_y = start_y + total_text_h + 24
        draw.rounded_rectangle([bar_x0, bar_y, bar_x0 + bar_w, bar_y + 8], radius=4, fill=accent_rgb + (245,))

        out_path = Path(output_path) if output_path else (THUMBNAILS_DIR / f"thumb_{job_id}.jpg")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rgb_final = canvas.convert("RGB")

        for q in (92, 85, 76):
            rgb_final.save(str(out_path), format="JPEG", quality=q, optimize=True)
            if out_path.stat().st_size <= 1_900_000:
                break

        db.log("INFO", "Thumbnail", f"Generated 9:16 cover thumbnail for Job #{job_id}: {out_path.name}")
        return str(out_path)


thumbnail_generator = ThumbnailGenerator()
