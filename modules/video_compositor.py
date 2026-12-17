import os
import re
import subprocess
import random
import shutil
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from PIL import Image, ImageDraw, ImageFont
from config import BASE_DIR, VIDEOS_DIR, ASSETS_DIR, FONTS_DIR, AUDIO_SFX_DIR, CACHE_DIR
from modules.database import db

class VideoCompositor:
    def __init__(self):
        self.output_dir = VIDEOS_DIR
        self.cache_dir = CACHE_DIR
        self.ffmpeg_bin = self._find_ffmpeg()

    def _find_ffmpeg(self) -> str:
        """Locates ffmpeg executable in PATH or standard VPS/Windows locations."""
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            return ffmpeg
        # Windows Winget, local bundled, npm ffmpeg-static & Linux VPS paths
        import glob
        winget_candidates = glob.glob(
            os.path.expanduser(r"~\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffmpeg.exe")
        )
        candidates = [
            str(BASE_DIR / "node_modules" / "ffmpeg-static" / "ffmpeg"),
            str(BASE_DIR / "ffmpeg"),
            "/usr/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            r"C:\ffmpeg\bin\ffmpeg.exe",
            os.path.expanduser(r"~\AppData\Local\Microsoft\WindowsApps\ffmpeg.exe")
        ] + winget_candidates
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        return "ffmpeg"

    def _find_ffprobe(self) -> str:
        """Locates ffprobe executable."""
        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            return ffprobe
        import glob
        winget_candidates = glob.glob(
            os.path.expanduser(r"~\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffprobe.exe")
        )
        candidates = winget_candidates + [
            "/usr/bin/ffprobe",
            "/usr/local/bin/ffprobe",
            r"C:\ffmpeg\bin\ffprobe.exe",
            os.path.expanduser(r"~\AppData\Local\Microsoft\WindowsApps\ffprobe.exe")
        ]
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        return "ffprobe"

    def create_headline_card(
        self,
        title: str,
        category: str,
        job_id: int,
        font_path: Optional[Any] = None,
        border_color: tuple = (0, 229, 255, 180),
        badge_label: Optional[str] = None,
        persons_label: Optional[str] = None
    ) -> str:
        """Creates an attractive modern tech card overlay (1080x440 PNG) with themed font, accents & speaker tag."""
        card_path = self.cache_dir / f"headline_{job_id}.png"
        card_h = 460 if persons_label else 420
        img = Image.new("RGBA", (1080, card_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Load bold font
        font_headline = None
        font_badge = None

        candidate_fonts = []
        if font_path and os.path.exists(str(font_path)):
            candidate_fonts.append(font_path)
        candidate_fonts.extend([
            FONTS_DIR / "Anton.ttf",
            FONTS_DIR / "Impact.ttf",
            FONTS_DIR / "ArialBlack.ttf",
            FONTS_DIR / "BebasNeue.ttf",
            FONTS_DIR / "ArchivoBlack.ttf",
            FONTS_DIR / "SansBold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        ])

        for font_candidate in candidate_fonts:
            if os.path.exists(str(font_candidate)):
                try:
                    font_headline = ImageFont.truetype(str(font_candidate), 52)
                    break
                except Exception:
                    pass

        try:
            font_badge = ImageFont.truetype(str(FONTS_DIR / "SansBold.ttf"), 26)
        except Exception:
            font_badge = font_headline

        # Card container (Glassmorphic dark slate with themed neon border)
        card_bottom = 425 if persons_label else 380
        card_box = [60, 40, 1020, card_bottom]
        draw.rounded_rectangle(card_box, radius=24, fill=(10, 15, 29, 235), outline=border_color, width=3)

        # Badge: Category / Alert / Podcast
        badge_box = [90, 65, 450, 115]
        is_podcast = "podcast" in (badge_label or category).lower()
        is_ai = "ai" in category.lower() or "frontier" in category.lower()
        if is_podcast:
            badge_fill = (14, 165, 233, 240)
        elif is_ai:
            badge_fill = (168, 85, 247, 240)
        else:
            badge_fill = (239, 68, 68, 240)
        display_badge = (badge_label or category).upper()[:22]
        draw.rounded_rectangle(badge_box, radius=12, fill=badge_fill)
        draw.text((108, 75), display_badge, fill=(255, 255, 255, 255), font=font_badge)

        # Channel Branding Tag matching reference reel (>_ THE SPY)
        accent_rgb = border_color[:3] if len(border_color) >= 3 else (168, 85, 247)
        draw.rounded_rectangle([470, 65, 750, 115], radius=12, fill=(20, 28, 48, 240), outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 180), width=1)
        draw.text((485, 75), ">_ THE SPY", fill=accent_rgb, font=font_badge)

        # Two-Tone Headline text wrapping (strip emoji glyphs unsupported by bundled TTFs)
        clean_title = re.sub(r"[^\x20-\x7E]+", " ", title or "").strip()
        clean_title = re.sub(r"\s+", " ", clean_title)
        words = clean_title.split()
        lines = []
        cur_line = []
        for w in words:
            if len(" ".join(cur_line + [w])) <= 28:
                cur_line.append(w)
            else:
                lines.append(" ".join(cur_line))
                cur_line = [w]
        if cur_line:
            lines.append(" ".join(cur_line))

        y = 145
        for line_idx, line in enumerate(lines[:3]):
            line_words = line.split()
            if line_idx == 0 and len(line_words) >= 2:
                # Two-tone: word 1 white, word 2 accent neon color
                x = 95
                for w_i, lw in enumerate(line_words):
                    col = accent_rgb if w_i == 1 else (255, 255, 255)
                    draw.text((x, y), lw + " ", fill=col, font=font_headline)
                    bbox = draw.textbbox((x, y), lw + " ", font=font_headline)
                    x = bbox[2]
            else:
                draw.text((95, y), line, fill=(255, 255, 255, 255), font=font_headline)
            y += 68

        if persons_label:
            clean_persons = persons_label.strip()[:48]
            draw.rounded_rectangle([90, 355, 990, 405], radius=10, fill=(20, 28, 48, 240), outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 140), width=1)
            draw.text((108, 366), f"FEATURING: {clean_persons.upper()}", fill=accent_rgb, font=font_badge)

        img.save(card_path, "PNG")
        return str(card_path)

    def create_podcast_hud_overlay(
        self,
        job_id: int,
        persons_label: Optional[str] = None,
        border_color: tuple = (0, 229, 255, 210)
    ) -> str:
        """
        Creates a transparent 1080x1920 HUD overlay (top >_ THE SPY bar + corner brackets + featuring pill)
        for podcast video layouts so real speakers remain clearly visible with branded framing.
        """
        hud_path = self.cache_dir / f"podcast_hud_{job_id}.png"
        img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        accent_rgb = border_color[:3] if len(border_color) >= 3 else (0, 229, 255)
        try:
            font_brand = ImageFont.truetype(str(FONTS_DIR / "SansBold.ttf"), 30)
            font_sm = ImageFont.truetype(str(FONTS_DIR / "SansBold.ttf"), 22)
        except Exception:
            font_brand = ImageFont.load_default()
            font_sm = font_brand

        # Outer border + corner brackets
        d.rectangle([20, 20, 1060, 1900], outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 160), width=2)
        L = 50
        for pts in [
            [(20, 20), (20 + L, 20)], [(20, 20), (20, 20 + L)],
            [(1060, 20), (1060 - L, 20)], [(1060, 20), (1060, 20 + L)],
            [(20, 1900), (20 + L, 1900)], [(20, 1900), (20, 1900 - L)],
            [(1060, 1900), (1060 - L, 1900)], [(1060, 1900), (1060, 1900 - L)],
        ]:
            d.line(pts, fill=accent_rgb + (235,), width=4)

        # Top persistent HUD bar
        d.rounded_rectangle([40, 35, 1040, 165], radius=16, fill=(10, 15, 29, 225), outline=accent_rgb + (220,), width=2)
        d.rounded_rectangle([55, 50, 420, 100], radius=10, fill=(20, 28, 48, 240), outline=accent_rgb + (180,), width=1)
        d.text((70, 58), ">_", fill=accent_rgb, font=font_brand)
        d.text((115, 58), "THE SPY", fill=(255, 255, 255), font=font_brand)

        d.rounded_rectangle([445, 50, 1025, 100], radius=10, fill=(232, 121, 249, 215))
        d.text((470, 60), "PODCAST BREAKDOWN", fill=(255, 255, 255), font=font_brand)

        feat = (persons_label or "LIVE PODCAST SPEAKERS").upper()[:54]
        d.text((60, 118), f"FEATURING: {feat}", fill=(226, 232, 240), font=font_sm)

        img.save(hud_path, "PNG")
        return str(hud_path)

    def generate_cyber_background_loop(
        self,
        duration: float,
        job_id: int,
        script_text: str = None,
        word_timings: List[Dict[str, Any]] = None,
        is_podcast: bool = False,
        persons_label: str = "PODCAST SPEAKERS"
    ) -> str:
        """
        Generates dynamic multi-scene 9:16 background cutting between high-tech scenes
        with visual cuts dynamically synchronized to the storytelling vibe.
        """
        from modules.scene_generator import generate_multi_scene_video
        bg_video = self.cache_dir / f"cyber_bg_{job_id}.mp4"
        generate_multi_scene_video(
            duration=duration,
            output_path=str(bg_video),
            ffmpeg_bin=self.ffmpeg_bin,
            script_text=script_text,
            word_timings=word_timings,
            job_id=job_id,
            is_podcast=is_podcast,
            persons_label=persons_label
        )
        return str(bg_video)

    def get_audio_duration(self, audio_path: str) -> float:
        """Extracts exact duration in seconds from audio file using ffprobe."""
        ffprobe_bin = self._find_ffprobe()
        cmd = [
            ffprobe_bin, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            audio_path
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
            return float(res.stdout.strip())
        except Exception:
            # Fallback estimation based on file size if ffprobe is absent
            size = os.path.getsize(audio_path)
            return max(15.0, size / 16000.0)

    def compose_video(
        self,
        job_id: int,
        title: str,
        category: str,
        audio_path: str,
        subtitles_path: str,
        font_path: Optional[Any] = None,
        border_color: tuple = (0, 229, 255, 180),
        script_text: str = None,
        word_timings: List[Dict[str, Any]] = None,
        output_filename: str = None,
        custom_bg_video: Optional[str] = None,
        badge_label: Optional[str] = None,
        persons_label: Optional[str] = None,
        overlay_hud: bool = False,
        preserve_sync: bool = False
    ) -> str:
        """
        Renders the complete 9:16 high-retention video:
        1. Procedural cyber background with story-matched scene cuts
        2. Animated headline badge card with themed font & accent
        3. Burned word-by-word viral subtitles with themed font & kinetic pop
        4. High-quality audio track
        """
        if not shutil.which("ffmpeg") and not os.path.exists(self.ffmpeg_bin):
            err_msg = (
                "FFmpeg is not installed or not in system PATH. "
                "On Ubuntu/Debian VPS, run: 'sudo apt install ffmpeg'. "
                "On Windows, download from https://www.gyan.dev/ffmpeg/builds/ and add bin to PATH."
            )
            db.log("ERROR", "VideoCompositor", err_msg)
            raise FileNotFoundError(err_msg)

        db.log("INFO", "VideoCompositor", f"Composing video for job #{job_id}")
        raw_audio_dur = self.get_audio_duration(audio_path)
        duration = raw_audio_dur if (preserve_sync and custom_bg_video) else (raw_audio_dur + 0.8)
        out_name = output_filename or f"short_{job_id}.mp4"
        output_file = self.output_dir / out_name

        # 1. Background video: custom 9:16 podcast clip if provided, else story-matched cyber 3D scenes
        if custom_bg_video and os.path.exists(custom_bg_video):
            bg_video = custom_bg_video
        else:
            bg_video = self.generate_cyber_background_loop(
                duration,
                job_id,
                script_text=script_text,
                word_timings=word_timings,
                is_podcast=bool(persons_label or (badge_label and "podcast" in badge_label.lower())),
                persons_label=persons_label or "PODCAST SPEAKERS"
            )

        # 2. Headline card with matching theme font, border & podcast persons attribution
        headline_png = self.create_headline_card(
            title,
            category,
            job_id,
            font_path=font_path,
            border_color=border_color,
            badge_label=badge_label,
            persons_label=persons_label
        )

        # 3. Escape subtitle and font paths for FFmpeg filter syntax
        escaped_sub_path = subtitles_path.replace("\\", "/").replace(":", "\\:")
        escaped_fonts_dir = str(FONTS_DIR).replace("\\", "/").replace(":", "\\:")

        fade_out_st = max(0.5, duration - 0.45)
        if overlay_hud and custom_bg_video and os.path.exists(custom_bg_video):
            hud_png = self.create_podcast_hud_overlay(job_id, persons_label=persons_label, border_color=border_color)
            filter_complex = (
                f"[0:v][3:v]overlay=0:0[with_hud];"
                f"[with_hud][1:v]overlay=0:180:enable='between(t,0,4.2)'[with_card];"
                f"[with_card]subtitles='{escaped_sub_path}':fontsdir='{escaped_fonts_dir}',"
                f"fade=t=in:st=0:d=0.20,fade=t=out:st={fade_out_st:.2f}:d=0.45[outv];"
                f"[2:a]afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out_st:.2f}:d=0.45[outa]"
            )
            cmd = [
                self.ffmpeg_bin, "-y",
                "-i", bg_video,
                "-loop", "1", "-i", headline_png,
                "-i", audio_path,
                "-loop", "1", "-i", hud_png,
                "-filter_complex", filter_complex,
                "-map", "[outv]",
                "-map", "[outa]",
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "22",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-shortest",
                str(output_file)
            ]
        else:
            # Place headline card below upper podcast speaker window when custom_bg_video is used
            card_y = 815 if (custom_bg_video and os.path.exists(custom_bg_video)) else 120
            filter_complex = (
                f"[0:v][1:v]overlay=0:{card_y}:enable='between(t,0,4.5)'[with_card];"
                f"[with_card]subtitles='{escaped_sub_path}':fontsdir='{escaped_fonts_dir}',"
                f"fade=t=in:st=0:d=0.20,fade=t=out:st={fade_out_st:.2f}:d=0.45[outv];"
                f"[2:a]afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out_st:.2f}:d=0.45[outa]"
            )

            cmd = [
                self.ffmpeg_bin, "-y",
                "-i", bg_video,
                "-loop", "1", "-i", headline_png,
                "-i", audio_path,
                "-filter_complex", filter_complex,
                "-map", "[outv]",
                "-map", "[outa]",
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "22",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-shortest",
                str(output_file)
            ]

        db.log("INFO", "VideoCompositor", f"Rendering with FFmpeg: {output_file.name}")
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        if process.returncode != 0:
            db.log("ERROR", "VideoCompositor", f"FFmpeg failed: {process.stderr[-500:]}")
            raise RuntimeError(f"Video composition failed: {process.stderr[-400:]}")

        db.log("INFO", "VideoCompositor", f"Video render successful: {output_file.name}")
        return str(output_file)

video_compositor = VideoCompositor()
