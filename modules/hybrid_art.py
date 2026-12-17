import hashlib
import io
import os
from base64 import b64decode
from pathlib import Path
from typing import Optional

import requests
from PIL import Image

import config
from config import CACHE_DIR, GEMINI_API_KEYS
from modules.database import db

PLATES_DIR = CACHE_DIR / "art_plates"
PLATES_DIR.mkdir(parents=True, exist_ok=True)


class HybridArtEngine:
    """
    Hybrid AI visual plate generator (Nano Banana / Gemini Image Gen concept with safe fallback):
    - When `ENABLE_AI_IMAGE_PLATES` is true and a key is available, optionally requests
      a stylized hero visual plate and caches it to `storage/cache/art_plates/`.
    - Gracefully falls back to `None` on network/quota/unsupported errors so pure-Python
      procedural cutaways, charts, and paper collages remain 100% reliable.
    """

    def __init__(self):
        self.plates_dir = PLATES_DIR
        self._image_gen_disabled_for_session = False

    def is_enabled(self) -> bool:
        val = (os.getenv("ENABLE_AI_IMAGE_PLATES") or getattr(config, "ENABLE_AI_IMAGE_PLATES", "false")).strip().lower()
        return val in ("true", "1", "yes", "auto")

    def generate_hero_plate(
        self,
        topic: str,
        visual_style: str = "zack_3d",
        width: int = 720,
        height: int = 720,
    ) -> Optional[str]:
        """Returns cached path to an AI-generated hero illustration, or None to use procedural geometry."""
        digest = hashlib.sha1(f"{visual_style}:{topic[:120]}".encode("utf-8")).hexdigest()[:14]
        cached = self.plates_dir / f"plate_{visual_style}_{digest}.png"
        if cached.exists() and cached.stat().st_size > 4096:
            return str(cached)

        if self._image_gen_disabled_for_session or not self.is_enabled() or not GEMINI_API_KEYS:
            return None

        style_prompts = {
            "zack_3d": (
                "Clean 3D Pixar-adjacent technical cutaway render on deep obsidian studio backdrop #060912, "
                "cold electric blue rim light and warm amber key contrast, translucent x-ray cross-section showing "
                "internal microchip/server circuits, no text, square frame."
            ),
            "saas_launch": (
                "Ultra-clean minimalist dark obsidian SaaS hardware/UI isometric visual icon, studio rim lighting "
                "with subtle acid-lime #B8EF43 glow and cyan reflections, zero text, centered composition."
            ),
            "vox_collage": (
                "1960s archival halftone magazine paper cutout illustration on off-white paper, vintage ink shading, "
                "subtle cobalt blue accent, zero text."
            ),
            "explainer": (
                "Minimal editorial sketch illustration on warm cream studio paper with fine charcoal ink and coral #E85D4A accent, zero text."
            ),
        }
        prompt_text = f"Subject: {topic[:140]}. {style_prompts.get(visual_style, style_prompts['zack_3d'])}"

        api_key = GEMINI_API_KEYS[0]
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.0-flash-exp-image-generation:generateContent?key={api_key}"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt_text}]}],
            "generationConfig": {"responseModalities": ["IMAGE"]},
        }
        try:
            resp = requests.post(url, json=payload, timeout=8)
            if resp.status_code != 200:
                if resp.status_code in (400, 403, 404):
                    self._image_gen_disabled_for_session = True
                return None

            data = resp.json()
            candidates = data.get("candidates") or []
            for cand in candidates:
                parts = cand.get("content", {}).get("parts", [])
                for part in parts:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        raw_bytes = b64decode(inline["data"])
                        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
                        img = img.resize((width, height), Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS)
                        img.save(cached, "PNG")
                        db.log("INFO", "HybridArt", f"Cached AI hero artwork plate: {cached.name}")
                        return str(cached)
        except Exception:
            return None
        return None


hybrid_art_engine = HybridArtEngine()
