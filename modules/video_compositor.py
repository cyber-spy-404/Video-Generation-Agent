import os
import re
import subprocess
import random
import shutil
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from PIL import Image, ImageDraw, ImageFont
from config import BASE_DIR, CHANNEL_NAME, VIDEOS_DIR, ASSETS_DIR, FONTS_DIR, AUDIO_SFX_DIR, CACHE_DIR
from modules.database import db
from modules.style_rotator import style_rotator
from modules.sfx_engine import vox_sfx_engine
from modules.voice_engine import voice_engine, resolve_pacing_profile, resolve_sound_effects_mode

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

    def _create_vox_headline_card(
        self,
        title: str,
        category: str,
        job_id: int,
        font_path: Optional[Any] = None,
    ) -> str:
        """Creates a 1960s torn-paper editorial title card (1080x310 RGBA) for Vox Collage."""
        from modules.vox_collage_generator import (
            INK_BLACK,
            INK_MUTED,
            MUSTARD_YELLOW,
            POWDER_BLUE,
            STAMP_RED,
            TORN_WHITE,
            VOX_BLUE,
            _pick_blue_accent_word,
            paste_torn_cutout,
        )

        card_path = self.cache_dir / f"headline_{job_id}.png"
        # Clean hashtags/emojis for crisp editorial magazine display
        clean_title = re.sub(r"#\w+", "", title or "").strip()
        clean_title = re.sub(r"[\U00010000-\U0010ffff🚨🤖🔥⚡🔴⚠️]+", "", clean_title).strip()
        if not clean_title:
            clean_title = "Visual Story Breakdown"

        # Load Gloock editorial serif + Space Mono
        font_hl = None
        for cand in [font_path, FONTS_DIR / "Gloock.ttf", FONTS_DIR / "SansBold.ttf"]:
            if cand and os.path.exists(str(cand)):
                try:
                    font_hl = ImageFont.truetype(str(cand), 46)
                    break
                except Exception:
                    pass
        if font_hl is None:
            font_hl = ImageFont.load_default()

        try:
            font_mono = ImageFont.truetype(str(FONTS_DIR / "SpaceMono-Bold.ttf"), 20)
        except Exception:
            font_mono = font_hl

        inner_w, inner_h = 900, 224
        inner = Image.new("RGB", (inner_w, inner_h), TORN_WHITE)
        d = ImageDraw.Draw(inner)

        # Top archival header inside card
        d.rectangle([0, 0, inner_w, 50], fill=POWDER_BLUE)
        d.line([(0, 50), (inner_w, 50)], fill=INK_BLACK, width=3)
        brand = (CHANNEL_NAME or "THE SPY").upper()
        cat_clean = re.sub(r"[^A-Za-z0-9 &/-]", "", (category or "STORY").upper()).strip()[:28]
        d.text((24, 14), f"{brand} // {cat_clean}", fill=INK_BLACK, font=font_mono)
        d.text((inner_w - 170, 14), "VOX COLLAGE", fill=STAMP_RED, font=font_mono)

        # Wrap headline into max 2 lines and pick 1 signature Cobalt Blue accent word
        words = clean_title.split()
        accent_idx = _pick_blue_accent_word(words)
        lines: List[List[Tuple[str, bool]]] = [[]]
        cur_chars = 0
        for idx, w in enumerate(words):
            is_blue = (idx == accent_idx)
            if cur_chars + len(w) + 1 > 30 and len(lines) < 2 and lines[-1]:
                lines.append([(w, is_blue)])
                cur_chars = len(w)
            else:
                lines[-1].append((w, is_blue))
                cur_chars += len(w) + 1

        if len(lines) == 1:
            y = 108
        else:
            y = 74

        for line in lines[:2]:
            x = 28
            for w, is_blue in line:
                col = VOX_BLUE if is_blue else INK_BLACK
                w_len = int(d.textlength(w, font=font_hl))
                if is_blue:
                    d.rectangle([x - 2, y + 48, x + w_len + 2, y + 56], fill=MUSTARD_YELLOW)
                d.text((x, y), w, fill=col, font=font_hl)
                x += int(d.textlength(w + " ", font=font_hl))
            y += 66

        # Composite onto transparent 1080x310 frame using torn paper border + masking tape
        canvas = Image.new("RGBA", (1080, 310), (0, 0, 0, 0))
        # Use paste_torn_cutout onto temporary canvas then preserve alpha cleanly
        from modules.vox_collage_generator import _get_torn_card_shell
        shell_bg, tape_overlay, pad = _get_torn_card_shell(inner_w, inner_h, 14, True, 901 + (job_id or 1), TORN_WHITE)
        card = shell_bg.copy()
        card.paste(inner, (pad, pad))
        card = Image.alpha_composite(card, tape_overlay)
        card = card.rotate(-0.6, expand=True, resample=Image.BILINEAR)
        dest_x = (1080 - card.width) // 2
        dest_y = max(0, (310 - card.height) // 2)
        canvas.alpha_composite(card, (dest_x, dest_y))
        canvas.save(card_path, "PNG")
        return str(card_path)

    def _create_explainer_headline_card(
        self,
        title: str,
        category: str,
        job_id: int,
        font_path: Optional[Any] = None,
    ) -> str:
        """Creates a tilted rounded paper-board title card (1080x310 RGBA) with Coral Italic + yellow highlighter."""
        from modules.explainer_generator import (
            BOARD_CARD,
            CARD_BORDER,
            CORAL_ACCENT,
            HIGHLIGHT_YELLOW,
            INK_DARK,
            _build_rounded_card_shell,
            draw_highlighter_swipe,
        )
        from modules.vox_collage_generator import _pick_blue_accent_word

        card_path = self.cache_dir / f"headline_{job_id}.png"
        clean_title = re.sub(r"#\w+", "", title or "").strip()
        clean_title = re.sub(r"[\U00010000-\U0010ffff🚨🤖🔥⚡🔴⚠️]+", "", clean_title).strip()
        if not clean_title:
            clean_title = "Explainer Breakdown"

        font_hl = None
        for cand in [font_path, FONTS_DIR / "Gloock.ttf", FONTS_DIR / "SansBold.ttf"]:
            if cand and os.path.exists(str(cand)):
                try:
                    font_hl = ImageFont.truetype(str(cand), 46)
                    break
                except Exception:
                    pass
        if font_hl is None:
            font_hl = ImageFont.load_default()

        font_italic = font_hl
        italic_path = FONTS_DIR / "InstrumentSerif-Italic.ttf"
        if italic_path.exists():
            try:
                font_italic = ImageFont.truetype(str(italic_path), 54)
            except Exception:
                font_italic = font_hl

        try:
            font_mono = ImageFont.truetype(str(FONTS_DIR / "SpaceMono-Bold.ttf"), 20)
        except Exception:
            font_mono = font_hl

        inner_w, inner_h = 900, 224
        inner = Image.new("RGB", (inner_w, inner_h), BOARD_CARD)
        d = ImageDraw.Draw(inner)

        # Warm paper header strip + coral pill
        d.rectangle([0, 0, inner_w, 52], fill=(246, 241, 231))
        d.line([(0, 52), (inner_w, 52)], fill=CARD_BORDER, width=2)
        d.rounded_rectangle([20, 10, 178, 42], radius=10, fill=CORAL_ACCENT)
        d.text((34, 15), "EXPLAINER", fill=BOARD_CARD, font=font_mono)

        brand = (CHANNEL_NAME or "THE SPY").upper()
        cat_clean = re.sub(r"[^A-Za-z0-9 &/-]", "", (category or "STORY").upper()).strip()[:28]
        d.text((196, 15), f"{brand} // {cat_clean}", fill=INK_DARK, font=font_mono)

        words = clean_title.split()
        accent_idx = _pick_blue_accent_word(words)
        lines: List[List[Tuple[str, bool]]] = [[]]
        cur_chars = 0
        for idx, w in enumerate(words):
            is_coral = (idx == accent_idx)
            if cur_chars + len(w) + 1 > 30 and len(lines) < 2 and lines[-1]:
                lines.append([(w, is_coral)])
                cur_chars = len(w)
            else:
                lines[-1].append((w, is_coral))
                cur_chars += len(w) + 1

        y = 104 if len(lines) == 1 else 70
        for line in lines[:2]:
            x = 28
            for w, is_coral in line:
                fnt = font_italic if is_coral else font_hl
                col = CORAL_ACCENT if is_coral else INK_DARK
                w_len = int(d.textlength(w, font=fnt))
                if is_coral:
                    draw_highlighter_swipe(d, x - 4, y + 10, x + w_len + 6, y + 48, HIGHLIGHT_YELLOW, progress=1.0)
                d.text((x, y), w, fill=col, font=fnt)
                x += int(d.textlength(w + " ", font=fnt))
            y += 66

        canvas = Image.new("RGBA", (1080, 310), (0, 0, 0, 0))
        shell, mask = _build_rounded_card_shell(inner_w, inner_h, 28)
        card = shell.copy()
        card.paste(inner, (36, 36), mask)
        card = card.rotate(-0.9, expand=True, resample=Image.BILINEAR)
        dest_x = (1080 - card.width) // 2
        dest_y = max(0, (310 - card.height) // 2)
        canvas.alpha_composite(card, (dest_x, dest_y))
        canvas.save(card_path, "PNG")
        return str(card_path)

    def _create_dark_studio_card(
        self,
        title: str,
        category: str,
        job_id: int,
        font_path: Optional[Any] = None,
        border_color: tuple = (0, 229, 255, 180),
        studio_tag: str = ">_ THE SPY",
        font_priority: Optional[List[str]] = None,
        badge_label: Optional[str] = None,
        persons_label: Optional[str] = None,
    ) -> str:
        """Creates a dark studio glassmorphic title card shared across dark_cyber, zack_3d, saas_launch, and podcast frames."""
        card_path = self.cache_dir / f"headline_{job_id}.png"
        card_h = 460 if persons_label else 420
        img = Image.new("RGBA", (1080, card_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        font_headline = None
        candidate_fonts = []
        if font_path and os.path.exists(str(font_path)):
            candidate_fonts.append(font_path)
        for fn in (font_priority or ["Anton.ttf", "Impact.ttf", "ArialBlack.ttf", "BebasNeue.ttf", "ArchivoBlack.ttf", "SansBold.ttf"]):
            candidate_fonts.append(FONTS_DIR / fn)
        candidate_fonts.append("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")

        for font_candidate in candidate_fonts:
            if os.path.exists(str(font_candidate)):
                try:
                    font_headline = ImageFont.truetype(str(font_candidate), 52)
                    break
                except Exception:
                    pass
        if font_headline is None:
            font_headline = ImageFont.load_default()

        try:
            font_badge = ImageFont.truetype(str(FONTS_DIR / "SansBold.ttf"), 25)
        except Exception:
            font_badge = font_headline

        card_bottom = 425 if persons_label else 380
        card_box = [60, 40, 1020, card_bottom]
        draw.rounded_rectangle(card_box, radius=24, fill=(10, 15, 29, 238), outline=border_color, width=3)

        accent_rgb = border_color[:3] if len(border_color) >= 3 else (56, 189, 248)
        is_podcast = "podcast" in (badge_label or category or "").lower()
        is_ai = "ai" in (category or "").lower() or "frontier" in (category or "").lower()
        if is_podcast:
            badge_fill = (14, 165, 233, 240)
        elif is_ai:
            badge_fill = (168, 85, 247, 240)
        else:
            badge_fill = (accent_rgb[0], accent_rgb[1], accent_rgb[2], 230)
        cat_txt = re.sub(r"[^A-Za-z0-9 &/:-]", "", (badge_label or category or "TECH").upper()).strip()[:24]
        draw.rounded_rectangle([90, 65, 530, 115], radius=12, fill=badge_fill)
        badge_ink = (10, 12, 18, 255) if sum(badge_fill[:3]) > 460 else (255, 255, 255, 255)
        draw.text((108, 76), cat_txt, fill=badge_ink, font=font_badge)

        draw.rounded_rectangle([550, 65, 860, 115], radius=12, fill=(20, 28, 48, 240), outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 180), width=1)
        draw.text((568, 76), studio_tag[:18], fill=accent_rgb, font=font_badge)

        clean_title = re.sub(r"#\w+", "", title or "").strip()
        clean_title = re.sub(r"[^\x20-\x7E]+", " ", clean_title).strip()
        clean_title = re.sub(r"\s+", " ", clean_title) or "Tech Breakdown"
        words = clean_title.split()
        lines = []
        cur_line = []
        for w in words:
            candidate = " ".join(cur_line + [w])
            if cur_line and draw.textlength(candidate, font=font_headline) > 830:
                lines.append(" ".join(cur_line))
                cur_line = [w]
            else:
                cur_line.append(w)
        if cur_line:
            lines.append(" ".join(cur_line))

        y = 145
        for line_idx, line in enumerate(lines[:3]):
            line_words = line.split()
            if line_idx == 0 and len(line_words) >= 2:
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

    def create_headline_card(
        self,
        title: str,
        category: str,
        job_id: int,
        font_path: Optional[Any] = None,
        border_color: tuple = (0, 229, 255, 180),
        visual_style: Optional[str] = None,
        badge_label: Optional[str] = None,
        persons_label: Optional[str] = None,
    ) -> str:
        """Creates the top title card overlay matching the active video style."""
        if persons_label or badge_label:
            return self._create_dark_studio_card(
                title, category, job_id, font_path=font_path, border_color=border_color,
                studio_tag=">_ THE SPY", badge_label=badge_label, persons_label=persons_label,
            )
        active_style, _ = style_rotator.resolve_visual_style(job_id=job_id, video_style=visual_style)
        if active_style == "vox_collage":
            return self._create_vox_headline_card(title, category, job_id, font_path=font_path)
        if active_style == "explainer":
            return self._create_explainer_headline_card(title, category, job_id, font_path=font_path)
        if active_style == "zack_3d":
            return self._create_dark_studio_card(
                title, category, job_id, font_path=font_path,
                border_color=(34, 211, 238, 220), studio_tag="3D X-RAY LAB",
                font_priority=["Anton.ttf", "Impact.ttf", "SansBold.ttf"],
            )
        if active_style == "saas_launch":
            return self._create_dark_studio_card(
                title, category, job_id, font_path=font_path,
                border_color=(184, 239, 67, 230), studio_tag="LAUNCH // STUDIO",
                font_priority=["ArchivoBlack.ttf", "SansBold.ttf", "Gloock.ttf"],
            )
        return self._create_dark_studio_card(
            title, category, job_id, font_path=font_path, border_color=border_color, studio_tag=">_ THE SPY"
        )

    def generate_vox_background_loop(
        self,
        duration: float,
        job_id: int,
        title: str = "",
        script_text: str = None,
        word_timings: List[Dict[str, Any]] = None
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Generates a 9:16 Vox Collage paper-cutout documentary video track + storyboard cues."""
        from modules.vox_collage_generator import generate_vox_collage_video
        bg_video = self.cache_dir / f"vox_bg_{job_id}.mp4"
        timeline = generate_vox_collage_video(
            duration=duration,
            output_path=str(bg_video),
            ffmpeg_bin=self.ffmpeg_bin,
            title=title,
            script_text=script_text,
            word_timings=word_timings,
            job_id=job_id
        )
        return str(bg_video), timeline

    def generate_explainer_background_loop(
        self,
        duration: float,
        job_id: int,
        title: str = "",
        script_text: str = None,
        word_timings: List[Dict[str, Any]] = None
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Generates a 9:16 gliding paper-board Explainer video track + storyboard cues."""
        from modules.explainer_generator import generate_explainer_video
        bg_video = self.cache_dir / f"explainer_bg_{job_id}.mp4"
        timeline = generate_explainer_video(
            duration=duration,
            output_path=str(bg_video),
            ffmpeg_bin=self.ffmpeg_bin,
            title=title,
            script_text=script_text,
            word_timings=word_timings,
            job_id=job_id
        )
        return str(bg_video), timeline

    def generate_zack_background_loop(
        self,
        duration: float,
        job_id: int,
        title: str = "",
        script_text: str = None,
        word_timings: List[Dict[str, Any]] = None
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Generates a 9:16 Zack D. 3D X-Ray cutaway video track + storyboard cues."""
        from modules.zack_3d_generator import generate_zack_3d_video
        bg_video = self.cache_dir / f"zack_bg_{job_id}.mp4"
        timeline = generate_zack_3d_video(
            duration=duration,
            output_path=str(bg_video),
            ffmpeg_bin=self.ffmpeg_bin,
            title=title,
            script_text=script_text,
            word_timings=word_timings,
            job_id=job_id
        )
        return str(bg_video), timeline

    def generate_saas_background_loop(
        self,
        duration: float,
        job_id: int,
        title: str = "",
        script_text: str = None,
        word_timings: List[Dict[str, Any]] = None
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Generates a 9:16 SaaS Launch UI keynote video track + storyboard cues."""
        from modules.saas_launch_generator import generate_saas_launch_video
        bg_video = self.cache_dir / f"saas_bg_{job_id}.mp4"
        timeline = generate_saas_launch_video(
            duration=duration,
            output_path=str(bg_video),
            ffmpeg_bin=self.ffmpeg_bin,
            title=title,
            script_text=script_text,
            word_timings=word_timings,
            job_id=job_id
        )
        return str(bg_video), timeline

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

    def _build_ducked_audio_filters(
        self,
        has_bed: bool,
        active_style: str,
        silence_windows: List[Tuple[float, float]],
        pacing_prof: Optional[Dict[str, Any]] = None,
        bed_input_idx: int = 3,
    ) -> List[str]:
        """
        Builds FFmpeg filter chain for broadcast vocal + sidechain-ducked bed mixing
        (from ffmpeg-skill audio.py `duck_graph` + pre-climax hard-silence reveal cuts).
        Uses `dcshift=shift=0.000001` on the sidechain key so silence gaps never stall the gate.
        """
        if not has_bed:
            return ["[2:a]aresample=44100,aformat=channel_layouts=mono,apad=pad_dur=0.8[voice]"]

        prof = pacing_prof or resolve_pacing_profile(visual_style=active_style)
        duck_thresh = 10.0 ** (float(prof.get("duck_threshold_db", -26.0)) / 20.0)
        duck_cut = max(0.05, min(0.95, 1.0 - 10.0 ** (-float(prof.get("duck_amount_db", 12.0)) / 20.0)))
        duck_atk = float(prof.get("duck_attack_ms", 20.0))
        duck_rel = float(prof.get("duck_release_ms", 320.0))

        sub_vol = 0.20 if active_style in ("zack_3d", "saas_launch") else 0.14
        sub_chain = f"[{bed_input_idx}:a]aresample=44100,aformat=channel_layouts=mono,volume={sub_vol}"
        if silence_windows:
            cond = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in silence_windows)
            sub_chain += f",volume=enable='{cond}':volume=0"
        sub_chain += "[subbed]"

        return [
            "[2:a]aresample=44100,aformat=channel_layouts=mono,apad=pad_dur=0.8[vraw]",
            "[vraw]asplit=2[voice][sc_raw]",
            "[sc_raw]dcshift=shift=0.000001[sc]",
            sub_chain,
            "[subbed]asplit=2[mdry][mraw]",
            "[mraw]apad[mwet]",
            (
                f"[mwet][sc]sidechaingate=threshold={duck_thresh:.6f}:ratio=9000:range=0:"
                f"knee=1:attack={duck_atk:.1f}:release={duck_rel:.1f}[mspeech]"
            ),
            f"[mspeech]volume=-{duck_cut:.6f}[mcut]",
            "[mdry][mcut]amix=inputs=2:duration=first:normalize=0[ducked_bed]",
        ]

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
        visual_style: Optional[str] = None,
        custom_bg_video: Optional[str] = None,
        badge_label: Optional[str] = None,
        persons_label: Optional[str] = None,
        overlay_hud: bool = False,
        preserve_sync: bool = False,
    ) -> str:
        """
        Renders the complete 9:16 vertical video:
        - 'vox_collage': 1960s paper cut-out aesthetic, torn white borders, powder-blue sky,
          Gloock editorial serif with blue accent words, Foley scene SFX, and cream sticker captions.
        - 'explainer': Continuous gliding paper board, tilted rounded cards, hand-drawn highlights & arrows,
          coral italic kinetic typography, and warm studio captions.
        - 'zack_3d': Zack D. style dark 3D X-Ray cutaway + cold/warm rim light + ticking telemetry HUD.
        - 'saas_launch': Sleek SaaS product launch UI bento + acid-lime toggle + benchmark bars.
        - 'dark_cyber' (legacy): dark neon HUD scenes + glassmorphic title card.
        Audio bus layers a ducked documentary sub-bed (cut to hard silence right before reveals),
        scene Foley & vocal reaction SFX, and masters to -14.0 LUFS broadcast loudness.
        """
        if not shutil.which("ffmpeg") and not os.path.exists(self.ffmpeg_bin):
            err_msg = (
                "FFmpeg is not installed or not in system PATH. "
                "On Ubuntu/Debian VPS, run: 'sudo apt install ffmpeg'. "
                "On Windows, download from https://www.gyan.dev/ffmpeg/builds/ and add bin to PATH."
            )
            db.log("ERROR", "VideoCompositor", err_msg)
            raise FileNotFoundError(err_msg)

        is_custom_podcast_clip = bool(custom_bg_video and os.path.exists(custom_bg_video))
        is_podcast = bool(is_custom_podcast_clip or persons_label or (badge_label and "podcast" in badge_label.lower()))
        active_style = "dark_cyber" if is_custom_podcast_clip else style_rotator.resolve_visual_style(job_id=job_id, video_style=visual_style)[0]
        db.log("INFO", "VideoCompositor", f"Composing video for job #{job_id} (Style: {active_style})")
        raw_audio_dur = self.get_audio_duration(audio_path)
        duration = raw_audio_dur if (preserve_sync and is_custom_podcast_clip) else (raw_audio_dur + 0.8)
        out_name = output_filename or f"short_{job_id}.mp4"
        output_file = self.output_dir / out_name

        sfx_cues: List[Dict[str, Any]] = []
        sound_mode = resolve_sound_effects_mode()
        use_sfx = sound_mode == "cinematic" and not is_custom_podcast_clip
        use_bed = sound_mode in ("bed_only", "cinematic") and not is_custom_podcast_clip
        voice_cues = voice_engine.get_voice_cues(job_id) if use_sfx else []
        style_routes = {
            "vox_collage": (self.generate_vox_background_loop, 3.6, 104),
            "explainer": (self.generate_explainer_background_loop, 3.6, 98),
            "zack_3d": (self.generate_zack_background_loop, 3.6, 104),
            "saas_launch": (self.generate_saas_background_loop, 3.6, 104),
        }

        card_end = 4.5
        card_y = 120
        if is_custom_podcast_clip:
            bg_video = custom_bg_video
        elif active_style in style_routes:
            bg_fn, card_end, card_y = style_routes[active_style]
            bg_video, storyboard = bg_fn(
                duration,
                job_id,
                title=title,
                script_text=script_text,
                word_timings=word_timings
            )
            if use_sfx:
                sfx_cues = [
                    c for c in vox_sfx_engine.plan_sfx_cues(storyboard, voice_cues=voice_cues)
                    if os.path.exists(c["path"])
                ]
        else:
            bg_video = self.generate_cyber_background_loop(
                duration,
                job_id,
                script_text=script_text,
                word_timings=word_timings,
                is_podcast=is_podcast,
                persons_label=persons_label or "PODCAST SPEAKERS",
            )
            if use_sfx:
                sfx_cues = [
                    c for c in vox_sfx_engine.plan_sfx_cues([], voice_cues=voice_cues)
                    if os.path.exists(c["path"])
                ]

        # 2. Headline card matching active style
        headline_png = self.create_headline_card(
            title,
            category,
            job_id,
            font_path=font_path,
            border_color=border_color,
            visual_style=active_style,
            badge_label=badge_label,
            persons_label=persons_label,
        )

        # 3. Escape subtitle and font paths for FFmpeg filter syntax
        escaped_sub_path = subtitles_path.replace("\\", "/").replace(":", "\\:")
        escaped_fonts_dir = str(FONTS_DIR).replace("\\", "/").replace(":", "\\:")

        if is_custom_podcast_clip:
            fade_out_st = max(0.5, duration - 0.45)
            if overlay_hud:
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
                    "-map", "[outv]", "-map", "[outa]",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-shortest",
                    str(output_file)
                ]
            else:
                filter_complex = (
                    f"[0:v][1:v]overlay=0:815:enable='between(t,0,4.5)'[with_card];"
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
                    "-map", "[outv]", "-map", "[outa]",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-shortest",
                    str(output_file)
                ]
        else:
            video_filter = (
                f"[0:v][1:v]overlay=0:{card_y}:enable='between(t,0,{card_end})'[with_card];"
                f"[with_card]subtitles='{escaped_sub_path}':fontsdir='{escaped_fonts_dir}'[outv]"
            )

            cmd = [
                self.ffmpeg_bin, "-y",
                "-i", bg_video,
                "-loop", "1", "-i", headline_png,
                "-i", audio_path,
            ]

            # 4. Audio mixing: honors SOUND_EFFECTS_MODE ('clean' voice-only, 'bed_only', or 'cinematic') + -14.0 LUFS Master
            sub_bed_path = vox_sfx_engine.get_sub_bed_path() if use_bed else None
            silence_windows = vox_sfx_engine.extract_silence_windows(voice_cues) if use_sfx else []
            has_bed = bool(use_bed and sub_bed_path and os.path.exists(sub_bed_path))
            pacing_prof = resolve_pacing_profile(visual_style=active_style)
            audio_filters = self._build_ducked_audio_filters(
                has_bed=has_bed,
                active_style=active_style,
                silence_windows=silence_windows,
                pacing_prof=pacing_prof,
                bed_input_idx=3,
            )
            mix_labels = ["[voice]", "[ducked_bed]"] if has_bed else ["[voice]"]
            next_input_idx = 3

            if has_bed:
                cmd.extend(["-stream_loop", "-1", "-t", f"{duration:.3f}", "-i", sub_bed_path])
                next_input_idx += 1

            for idx, cue in enumerate(sfx_cues):
                cmd.extend(["-i", cue["path"]])
                delay_ms = max(0, int(round(cue["time"] * 1000)))
                vol = cue.get("volume", 0.20)
                lbl = f"sfx{idx}"
                audio_filters.append(f"[{next_input_idx}:a]volume={vol},adelay={delay_ms}|{delay_ms}[{lbl}]")
                mix_labels.append(f"[{lbl}]")
                next_input_idx += 1

            audio_filters.append(
                f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
                "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100[outa]"
            )
            filter_complex = f"{video_filter};{';'.join(audio_filters)}"

            cmd.extend([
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
            ])

        db.log("INFO", "VideoCompositor", f"Rendering with FFmpeg: {output_file.name}")
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        if process.returncode != 0:
            db.log("ERROR", "VideoCompositor", f"FFmpeg failed: {process.stderr[-500:]}")
            raise RuntimeError(f"Video composition failed: {process.stderr[-400:]}")

        db.log("INFO", "VideoCompositor", f"Video render successful: {output_file.name}")
        return str(output_file)

video_compositor = VideoCompositor()
