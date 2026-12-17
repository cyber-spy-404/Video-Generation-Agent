import os
import subprocess
from functools import lru_cache
from typing import Callable, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

import config
from config import FONTS_DIR

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    np = None
    HAS_NUMPY = False

WIDTH = 1080
HEIGHT = 1920


def get_render_fps() -> int:
    """Returns configured frame rate (default 30 FPS matching modern vertical motion standards)."""
    raw = os.getenv("VIDEO_FPS") or getattr(config, "VIDEO_FPS", 30)
    try:
        fps = int(raw)
    except Exception:
        fps = 30
    return max(15, min(60, fps))


@lru_cache(maxsize=16)
def load_studio_fonts() -> Dict[str, ImageFont.FreeTypeFont]:
    def _try(candidates: List[str], size: int) -> ImageFont.FreeTypeFont:
        for fname in candidates:
            p = FONTS_DIR / fname
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    pass
        return ImageFont.load_default()

    return {
        "display_xl": _try(["Anton.ttf", "Impact.ttf", "SansBold.ttf"], 76),
        "display_lg": _try(["Anton.ttf", "Impact.ttf", "SansBold.ttf"], 58),
        "serif_xl": _try(["Gloock.ttf", "SansBold.ttf"], 68),
        "serif_lg": _try(["Gloock.ttf", "SansBold.ttf"], 54),
        "sans_xl": _try(["ArchivoBlack.ttf", "SansBold.ttf"], 56),
        "sans_lg": _try(["SansBold.ttf", "ArchivoBlack.ttf"], 36),
        "sans_md": _try(["SansBold.ttf", "ArchivoBlack.ttf"], 26),
        "sans_sm": _try(["SansBold.ttf", "ArchivoBlack.ttf"], 21),
        "mono_xl": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 54),
        "mono_lg": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 32),
        "mono_md": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 23),
        "mono_sm": _try(["SpaceMono-Bold.ttf", "CodeFont.ttf", "SansBold.ttf"], 18),
    }


@lru_cache(maxsize=12)
def get_dark_studio_backdrop(
    base_rgb: Tuple[int, int, int] = (7, 11, 20),
    left_glow_rgb: Tuple[int, int, int] = (56, 189, 248),
    right_glow_rgb: Tuple[int, int, int] = (245, 158, 11),
    grid_alpha: float = 0.06,
    seed: int = 33,
) -> Image.Image:
    """Builds and caches a 1080x1920 3D studio dark backdrop with dual rim-light radial gradients."""
    if HAS_NUMPY:
        rng = np.random.default_rng(seed)
        yy = np.linspace(0.0, 1.0, HEIGHT, dtype=np.float32)[:, None]
        xx = np.linspace(0.0, 1.0, WIDTH, dtype=np.float32)[None, :]

        # Cold backlight top-left + warm/accent rim bottom-right + center stage dome
        g_left = np.exp(-(((xx - 0.14) / 0.42) ** 2 + ((yy - 0.30) / 0.24) ** 2)) * 0.24
        g_right = np.exp(-(((xx - 0.88) / 0.42) ** 2 + ((yy - 0.56) / 0.26) ** 2)) * 0.20
        center_stage = np.exp(-(((xx - 0.50) / 0.48) ** 2 + ((yy - 0.44) / 0.28) ** 2)) * 0.12
        noise = rng.normal(0.0, 2.0, (HEIGHT, WIDTH, 1)).astype(np.float32)

        canvas = np.zeros((HEIGHT, WIDTH, 3), dtype=np.float32)
        for ch in range(3):
            canvas[:, :, ch] = (
                base_rgb[ch]
                + left_glow_rgb[ch] * g_left
                + right_glow_rgb[ch] * g_right
                + 28.0 * center_stage
            )
        canvas = np.clip(canvas + noise, 0, 255).astype(np.uint8)
        img = Image.fromarray(canvas, mode="RGB")
    else:
        img = Image.new("RGB", (WIDTH, HEIGHT), base_rgb)

    if grid_alpha > 0:
        d = ImageDraw.Draw(img)
        g_col = tuple(min(255, int(c + 26 * grid_alpha / 0.06)) for c in base_rgb)
        for gx in range(54, WIDTH, 54):
            for gy in range(132, HEIGHT - 96, 54):
                d.point((gx, gy), fill=g_col)
    return img


@lru_cache(maxsize=16)
def load_rounded_art_plate(plate_path: Optional[str], size: Tuple[int, int] = (460, 460)) -> Optional[Image.Image]:
    """Loads an optional AI-generated hero artwork plate masked cleanly with soft studio corners."""
    if not plate_path or not os.path.exists(plate_path):
        return None
    try:
        im = Image.open(plate_path).convert("RGBA").resize(size, Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS)
        mask = Image.new("L", size, 0)
        md = ImageDraw.Draw(mask)
        md.rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=28, fill=255)
        out = Image.new("RGBA", size, (0, 0, 0, 0))
        out.paste(im, (0, 0), mask)
        return out
    except Exception:
        return None


def encode_frames_ffmpeg(
    duration: float,
    fps: int,
    render_fn: Callable[[float], Image.Image],
    output_path: str,
    ffmpeg_bin: str,
) -> None:
    """Pipes RGB frames cleanly at `fps` into FFmpeg H.264 YUV420p output."""
    total_frames = max(1, int(duration * fps) + 1)
    cmd = [
        ffmpeg_bin, "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}",
        "-pix_fmt", "rgb24",
        "-r", str(fps),
        "-i", "-",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "21",
        "-pix_fmt", "yuv420p",
        "-t", str(duration),
        output_path,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for frame_idx in range(total_frames):
            t = frame_idx / float(fps)
            frame_img = render_fn(t)
            proc.stdin.write(frame_img.tobytes())
    finally:
        if proc.stdin:
            proc.stdin.close()
        proc.wait()

    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg video encoding exited with code {proc.returncode}")
