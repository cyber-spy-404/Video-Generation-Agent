import os
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import config
from config import FONTS_DIR, VOICE_NAME, VOICE_RATE, VOICE_PITCH

VALID_VIDEO_STYLES = (
    "daily_alternating",
    "vox_collage",
    "explainer",
    "zack_3d",
    "saas_launch",
    "dark_cyber",
)
DAILY_ALTERNATING_SEQUENCE = ("vox_collage", "explainer", "zack_3d", "saas_launch")

# Signature Vox Collage Presets (1960s Magazine Cut-Out Documentary Aesthetic)
# Consistent visual DNA across every video: Gloock editorial serif, warm paper + powder-blue sky,
# torn white cutout borders, and signature Cobalt Blue (#2563EB) accent highlight.
VOX_COLLAGE_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "vox_collage_editorial",
        "visual_style": "vox_collage",
        "name": "Vox Collage • 1960s Magazine Cut-Out",
        "voice": "en-US-AndrewNeural",
        "voice_rate": "+12%",
        "voice_pitch": "-1Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H00EB6325&",       # ASS BGR: Vox Cobalt Blue (RGB 37, 99, 235)
        "badge_border_rgb": (37, 99, 235, 240),  # Cobalt Blue
        "subtitle_style": "vox_collage",
        "persona": "Documentary Narrator"
    },
    {
        "id": "vox_collage_atlas",
        "visual_style": "vox_collage",
        "name": "Vox Collage • Vintage Atlas & Cut-Out",
        "voice": "en-US-BrianMultilingualNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H00EB6325&",
        "badge_border_rgb": (37, 99, 235, 240),
        "subtitle_style": "vox_collage",
        "persona": "Visual Essayist"
    },
    {
        "id": "vox_collage_broadsheet",
        "visual_style": "vox_collage",
        "name": "Vox Collage • Broadsheet & Archive",
        "voice": "en-GB-RyanNeural",
        "voice_rate": "+12%",
        "voice_pitch": "-1Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H00EB6325&",
        "badge_border_rgb": (37, 99, 235, 240),
        "subtitle_style": "vox_collage",
        "persona": "Archival Chronicler"
    },
    {
        "id": "vox_collage_blueprint",
        "visual_style": "vox_collage",
        "name": "Vox Collage • Paper Skyline & Ruler",
        "voice": "en-US-ChristopherNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H00EB6325&",
        "badge_border_rgb": (37, 99, 235, 240),
        "subtitle_style": "vox_collage",
        "persona": "Editorial Explainer"
    },
    {
        "id": "vox_collage_press",
        "visual_style": "vox_collage",
        "name": "Vox Collage • Press Proof & Stamp",
        "voice": "en-US-GuyNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H00EB6325&",
        "badge_border_rgb": (37, 99, 235, 240),
        "subtitle_style": "vox_collage",
        "persona": "Investigative Editor"
    },
    {
        "id": "vox_collage_journal",
        "visual_style": "vox_collage",
        "name": "Vox Collage • Newsprint & Tape",
        "voice": "en-US-BrianNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H00EB6325&",
        "badge_border_rgb": (37, 99, 235, 240),
        "subtitle_style": "vox_collage",
        "persona": "Feature Storyteller"
    },
    {
        "id": "vox_collage_chronicle",
        "visual_style": "vox_collage",
        "name": "Vox Collage • Powder-Blue Chronicle",
        "voice": "en-US-EricNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H00EB6325&",
        "badge_border_rgb": (37, 99, 235, 240),
        "subtitle_style": "vox_collage",
        "persona": "Documentary Host"
    }
]

# Signature Explainer Presets (Gliding Paper Board, Tilted Rounded Cards, Hand-Drawn Marks & Coral Italic)
EXPLAINER_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "explainer_studio_andrew",
        "visual_style": "explainer",
        "name": "Explainer • Paper Board & Coral Italic",
        "voice": "en-US-AndrewNeural",
        "voice_rate": "+12%",
        "voice_pitch": "-1Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H004A5DE8&",       # ASS BGR: Studio Coral (RGB 232, 93, 74)
        "badge_border_rgb": (232, 93, 74, 240),  # Coral Accent
        "subtitle_style": "explainer",
        "persona": "Visual Board Explainer"
    },
    {
        "id": "explainer_studio_brian_multi",
        "visual_style": "explainer",
        "name": "Explainer • Tilted Card Notebook",
        "voice": "en-US-BrianMultilingualNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H004A5DE8&",
        "badge_border_rgb": (232, 93, 74, 240),
        "subtitle_style": "explainer",
        "persona": "Systems Breakdown Host"
    },
    {
        "id": "explainer_studio_ryan",
        "visual_style": "explainer",
        "name": "Explainer • Hand-Drawn Brief",
        "voice": "en-GB-RyanNeural",
        "voice_rate": "+12%",
        "voice_pitch": "-1Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H004A5DE8&",
        "badge_border_rgb": (232, 93, 74, 240),
        "subtitle_style": "explainer",
        "persona": "Analytical Presenter"
    },
    {
        "id": "explainer_studio_christopher",
        "visual_style": "explainer",
        "name": "Explainer • Marker & Flow Desk",
        "voice": "en-US-ChristopherNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H004A5DE8&",
        "badge_border_rgb": (232, 93, 74, 240),
        "subtitle_style": "explainer",
        "persona": "Technical Storyteller"
    },
    {
        "id": "explainer_studio_guy",
        "visual_style": "explainer",
        "name": "Explainer • Studio Whiteboard",
        "voice": "en-US-GuyNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H004A5DE8&",
        "badge_border_rgb": (232, 93, 74, 240),
        "subtitle_style": "explainer",
        "persona": "Deep-Dive Explainer"
    },
    {
        "id": "explainer_studio_brian",
        "visual_style": "explainer",
        "name": "Explainer • Before & After Deck",
        "voice": "en-US-BrianNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H004A5DE8&",
        "badge_border_rgb": (232, 93, 74, 240),
        "subtitle_style": "explainer",
        "persona": "Concept Architect"
    },
    {
        "id": "explainer_studio_eric",
        "visual_style": "explainer",
        "name": "Explainer • Drafting Grid Series",
        "voice": "en-US-EricNeural",
        "voice_rate": "+12%",
        "voice_pitch": "+0Hz",
        "font_name": "Gloock",
        "font_file": "Gloock.ttf",
        "font_size": 76,
        "highlight_color": "&H004A5DE8&",
        "badge_border_rgb": (232, 93, 74, 240),
        "subtitle_style": "explainer",
        "persona": "Editorial Narrator"
    }
]

# Signature Zack D. 3D X-Ray Presets (Dark Studio Rim-Lit Cutaway + Live HUD Counters)
ZACK_3D_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "zack_3d_andrew",
        "visual_style": "zack_3d",
        "name": "Zack 3D • Obsidian X-Ray Cutaway",
        "voice": "en-US-AndrewNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Anton",
        "font_file": "Anton.ttf",
        "font_size": 84,
        "highlight_color": "&H00EED322&",       # ASS BGR: X-Ray Cyan (RGB 34, 211, 238)
        "badge_border_rgb": (34, 211, 238, 235),
        "subtitle_style": "zack_3d",
        "persona": "3D Cutaway Narrator"
    },
    {
        "id": "zack_3d_christopher",
        "visual_style": "zack_3d",
        "name": "Zack 3D • Cold Blue Rim Telemetry",
        "voice": "en-US-ChristopherNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Anton",
        "font_file": "Anton.ttf",
        "font_size": 84,
        "highlight_color": "&H00EED322&",
        "badge_border_rgb": (34, 211, 238, 235),
        "subtitle_style": "zack_3d",
        "persona": "Systems Cutaway Host"
    },
    {
        "id": "zack_3d_guy",
        "visual_style": "zack_3d",
        "name": "Zack 3D • Laser Slice Breakdown",
        "voice": "en-US-GuyNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Anton",
        "font_file": "Anton.ttf",
        "font_size": 84,
        "highlight_color": "&H00EED322&",
        "badge_border_rgb": (34, 211, 238, 235),
        "subtitle_style": "zack_3d",
        "persona": "Rapid X-Ray Explainer"
    },
]

# Signature SaaS Launch Motion Presets (Acid-Lime Bento UI + Keynote Metrics)
SAAS_LAUNCH_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "saas_launch_brian_multi",
        "visual_style": "saas_launch",
        "name": "SaaS Launch • Acid-Lime Bento Keynote",
        "voice": "en-US-BrianMultilingualNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Archivo Black",
        "font_file": "ArchivoBlack.ttf",
        "font_size": 78,
        "highlight_color": "&H0043EFB8&",       # ASS BGR: Acid Lime (RGB 184, 239, 67)
        "badge_border_rgb": (184, 239, 67, 240),
        "subtitle_style": "saas_launch",
        "persona": "Product Keynote Voice"
    },
    {
        "id": "saas_launch_ryan",
        "visual_style": "saas_launch",
        "name": "SaaS Launch • Benchmark Motion Deck",
        "voice": "en-GB-RyanNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Archivo Black",
        "font_file": "ArchivoBlack.ttf",
        "font_size": 78,
        "highlight_color": "&H0043EFB8&",
        "badge_border_rgb": (184, 239, 67, 240),
        "subtitle_style": "saas_launch",
        "persona": "Launch Presenter"
    },
    {
        "id": "saas_launch_eric",
        "visual_style": "saas_launch",
        "name": "SaaS Launch • Dark Glass Sprint",
        "voice": "en-US-EricNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Archivo Black",
        "font_file": "ArchivoBlack.ttf",
        "font_size": 78,
        "highlight_color": "&H0043EFB8&",
        "badge_border_rgb": (184, 239, 67, 240),
        "subtitle_style": "saas_launch",
        "persona": "Tech Release Host"
    },
]

# Legacy Dark Cyber Presets (selectable via VIDEO_STYLE=dark_cyber)
STYLE_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "cyber_yellow_impact",
        "name": "Electric Yellow & Deep Authoritative",
        "voice": "en-US-ChristopherNeural",
        "voice_rate": "+15%",
        "voice_pitch": "+0Hz",
        "font_name": "Impact",
        "font_file": "Impact.ttf",
        "font_size": 86,
        "highlight_color": "&H0000D7FF&",       # ASS BGR: Yellow (RGB 255, 215, 0)
        "badge_border_rgb": (255, 215, 0, 220), # Yellow/Gold
        "persona": "Lead Security Analyst"
    },
    {
        "id": "neon_cyan_anton",
        "name": "Electric Cyan & Rapid Explainer",
        "voice": "en-US-GuyNeural",
        "voice_rate": "+16%",
        "voice_pitch": "+0Hz",
        "font_name": "Anton",
        "font_file": "Anton.ttf",
        "font_size": 88,
        "highlight_color": "&H00FFFF00&",       # ASS BGR: Cyan (RGB 0, 255, 255)
        "badge_border_rgb": (0, 229, 255, 220), # Electric Cyan
        "persona": "Rapid Tech Explainer"
    },
    {
        "id": "matrix_green_bebas",
        "name": "Matrix Green & Tech Anchor",
        "voice": "en-US-AndrewNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Bebas Neue",
        "font_file": "BebasNeue.ttf",
        "font_size": 92,
        "highlight_color": "&H0000FF66&",       # ASS BGR: Matrix Green (RGB 102, 255, 0)
        "badge_border_rgb": (0, 255, 102, 220), # Matrix Green
        "persona": "Cyber Operations Anchor"
    },
    {
        "id": "cyber_orange_archivo",
        "name": "Cyber Orange & Threat Hunter",
        "voice": "en-US-EricNeural",
        "voice_rate": "+15%",
        "voice_pitch": "+0Hz",
        "font_name": "Archivo Black",
        "font_file": "ArchivoBlack.ttf",
        "font_size": 80,
        "highlight_color": "&H000078FF&",       # ASS BGR: Orange (RGB 255, 120, 0)
        "badge_border_rgb": (255, 120, 0, 220), # Cyber Orange
        "persona": "Incident Commander"
    },
    {
        "id": "neon_magenta_arialblack",
        "name": "Neon Magenta & Exploit Researcher",
        "voice": "en-US-BrianNeural",
        "voice_rate": "+15%",
        "voice_pitch": "+0Hz",
        "font_name": "Arial Black",
        "font_file": "ArialBlack.ttf",
        "font_size": 80,
        "highlight_color": "&H00FF3399&",       # ASS BGR: Magenta / Violet
        "badge_border_rgb": (220, 50, 255, 220),# Neon Magenta
        "persona": "Exploit Researcher"
    },
    {
        "id": "ice_gold_british_ryan",
        "name": "Amber Gold & British Intelligence",
        "voice": "en-GB-RyanNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Anton",
        "font_file": "Anton.ttf",
        "font_size": 88,
        "highlight_color": "&H0000E5FF&",       # ASS BGR: Bright Gold
        "badge_border_rgb": (255, 200, 0, 220), # Gold
        "persona": "Global Intel Wire"
    },
    {
        "id": "aqua_cyan_british_sonia",
        "name": "Electric Aqua & Tech Broadcaster",
        "voice": "en-US-BrianMultilingualNeural",
        "voice_rate": "+14%",
        "voice_pitch": "+0Hz",
        "font_name": "Impact",
        "font_file": "Impact.ttf",
        "font_size": 86,
        "highlight_color": "&H00FFFF33&",       # ASS BGR: Aqua Cyan
        "badge_border_rgb": (50, 240, 255, 220),# Aqua Cyan
        "persona": "Security Broadcaster"
    },
    {
        "id": "alex_cyberx_lavender",
        "name": "Alex.Cyberx Hinglish Lavender",
        "voice": "hi-IN-MadhurNeural",
        "voice_rate": "+20%",
        "voice_pitch": "+0Hz",
        "font_name": "Anton",
        "font_file": "Anton.ttf",
        "font_size": 88,
        "highlight_color": "&H00F755A8&",       # ASS BGR: Electric Lavender/Purple
        "badge_border_rgb": (168, 85, 247, 225),# Electric Purple
        "persona": "Alex.Cyberx Viral Narrator"
    },
    {
        "id": "podcast_gold_executive",
        "name": "Executive Podcast Gold",
        "voice": "hi-IN-MadhurNeural",
        "voice_rate": "+18%",
        "voice_pitch": "+0Hz",
        "font_name": "Bebas Neue",
        "font_file": "BebasNeue.ttf",
        "font_size": 92,
        "highlight_color": "&H0000D7FF&",       # ASS BGR: Luxury Gold
        "badge_border_rgb": (245, 158, 11, 225),# Amber Gold
        "persona": "Executive Podcast Host"
    },
    {
        "id": "crimson_podcast_breaking",
        "name": "Crimson Breaking Podcast",
        "voice": "hi-IN-MadhurNeural",
        "voice_rate": "+22%",
        "voice_pitch": "+0Hz",
        "font_name": "Impact",
        "font_file": "Impact.ttf",
        "font_size": 88,
        "highlight_color": "&H004444EF&",       # ASS BGR: Defcon Red
        "badge_border_rgb": (239, 68, 68, 225), # Crimson Red
        "persona": "Breaking News Anchor"
    },
    {
        "id": "noir_stealth_white",
        "name": "Noir Minimalist High-Contrast",
        "voice": "en-GB-RyanNeural",
        "voice_rate": "+15%",
        "voice_pitch": "+0Hz",
        "font_name": "Archivo Black",
        "font_file": "ArchivoBlack.ttf",
        "font_size": 82,
        "highlight_color": "&H00FFF0B3&",       # ASS BGR: Ice Cyan White
        "badge_border_rgb": (226, 232, 240, 220),# Crisp Silver White
        "persona": "Minimalist Storyteller"
    }
]

class StyleRotator:
    def __init__(self):
        self.presets = STYLE_PRESETS
        self.vox_presets = VOX_COLLAGE_PRESETS
        self.explainer_presets = EXPLAINER_PRESETS
        self.zack_presets = ZACK_3D_PRESETS
        self.saas_presets = SAAS_LAUNCH_PRESETS

    def list_presets(self) -> List[Dict[str, Any]]:
        """Returns lightweight metadata for all style presets (for UI/API)."""
        return [
            {
                "id": p["id"],
                "name": p["name"],
                "font_name": p["font_name"],
                "persona": p["persona"],
                "voice": p["voice"]
            }
            for p in self.presets
        ]

    @staticmethod
    def _get_learned_profile(raw: str) -> Optional[Dict[str, Any]]:
        try:
            from modules.style_analyzer import style_analyzer
            slug = raw.replace("custom:", "").strip().lower()
            learned = style_analyzer.load_learned_styles()
            return learned.get(slug)
        except Exception:
            return None

    @staticmethod
    def _normalize_video_style(raw: Optional[str]) -> str:
        val = (raw or "").strip().lower()
        if val in ("alternating", "daily", "vox_and_explainer", "split", "all_4"):
            return "daily_alternating"
        if val in ("zack", "zackd", "xray", "3d"):
            return "zack_3d"
        if val in ("saas", "launch", "keynote"):
            return "saas_launch"
        if val in VALID_VIDEO_STYLES:
            return val
        if val.startswith("custom:") or (val and StyleRotator._get_learned_profile(val) is not None):
            return val if val.startswith("custom:") else f"custom:{val}"
        return "daily_alternating"

    def get_video_style(self) -> str:
        """Returns active configured style ('daily_alternating', 'vox_collage', 'explainer', 'zack_3d', 'saas_launch', 'dark_cyber', or 'custom:<slug>')."""
        raw = os.getenv("VIDEO_STYLE") or getattr(config, "VIDEO_STYLE", "daily_alternating")
        return self._normalize_video_style(raw)

    def set_video_style(self, video_style: str) -> str:
        """Sets the active global video style at runtime and syncs config."""
        normalized = self._normalize_video_style(video_style)
        raw = (video_style or "").strip().lower()
        is_known = (
            normalized in VALID_VIDEO_STYLES
            or normalized.startswith("custom:")
        )
        if not raw or not is_known:
            raise ValueError(f"Unsupported video style '{video_style}'. Choose from: {VALID_VIDEO_STYLES}")
        os.environ["VIDEO_STYLE"] = normalized
        config.VIDEO_STYLE = normalized
        return normalized

    def resolve_visual_style(
        self,
        job_id: int = 1,
        video_style: Optional[str] = None,
        daily_slot: Optional[int] = None,
    ) -> Tuple[str, Optional[int]]:
        """
        Resolves concrete render engine ('vox_collage', 'explainer', 'zack_3d', 'saas_launch', 'dark_cyber').
        When 'daily_alternating', cycles slot 0->vox_collage, 1->explainer, 2->zack_3d, 3->saas_launch.
        """
        configured = self._normalize_video_style(video_style) if video_style else self.get_video_style()
        if configured.startswith("custom:"):
            prof = self._get_learned_profile(configured)
            if prof and prof.get("base_style") in VALID_VIDEO_STYLES:
                return prof["base_style"], daily_slot
            return "vox_collage", daily_slot

        if configured != "daily_alternating":
            return configured, daily_slot

        slot = daily_slot
        if slot is None:
            try:
                from modules.database import db
                slot = db.get_daily_video_slot(int(job_id))
            except Exception:
                slot = None
        if slot is None:
            slot = max(0, int(job_id) - 1)
        resolved = DAILY_ALTERNATING_SEQUENCE[int(slot) % len(DAILY_ALTERNATING_SEQUENCE)]
        return resolved, int(slot)

    def _resolve_font_path(self, font_filename: str, fallback_order: List[str]) -> Path:
        font_path = FONTS_DIR / font_filename
        if font_path.exists():
            return font_path
        for alt_name in fallback_order:
            alt = FONTS_DIR / alt_name
            if alt.exists():
                return alt
        return font_path

    def get_style_for_job(
        self,
        job_id: int = 1,
        video_style: Optional[str] = None,
        daily_slot: Optional[int] = None,
        style_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Selects the visual, font, subtitle, and voice style for a video job across all 4+ engines,
        or returns an explicitly chosen preset when `style_id` is specified.
        """
        if style_id and style_id != "auto":
            for candidate in (self.presets + self.vox_presets + self.explainer_presets + self.zack_presets + self.saas_presets):
                if candidate.get("id") == style_id:
                    preset = dict(candidate)
                    preset.setdefault("visual_style", video_style or "dark_cyber")
                    preset.setdefault("subtitle_style", preset["visual_style"])
                    preset["font_path"] = self._resolve_font_path(
                        str(preset.get("font_file", "Impact.ttf")), ["Impact.ttf", "ArialBlack.ttf", "SansBold.ttf"]
                    )
                    preset["style_summary"] = (
                        f"Style: {preset['visual_style'].upper()} | Voice: {preset['voice']} ({preset['voice_rate']}) | "
                        f"Font: {preset['font_name']} | Theme: {preset['name']}"
                    )
                    return preset

        configured_style = self._normalize_video_style(video_style) if video_style else self.get_video_style()
        learned_prof = self._get_learned_profile(configured_style) if configured_style.startswith("custom:") else None
        active_video_style, resolved_slot = self.resolve_visual_style(
            job_id=job_id,
            video_style=configured_style,
            daily_slot=daily_slot,
        )
        rotate_enabled = os.getenv("ROTATE_STYLES", "true").lower() in ("true", "1", "yes")
        pools = {
            "vox_collage": self.vox_presets,
            "explainer": self.explainer_presets,
            "zack_3d": self.zack_presets,
            "saas_launch": self.saas_presets,
            "dark_cyber": self.presets,
        }
        pool = pools.get(active_video_style, self.vox_presets)

        if not rotate_enabled:
            preset = dict(pool[0])
            preset["id"] = f"{active_video_style}_fixed"
            if active_video_style == "dark_cyber":
                preset["name"] = "Fixed Profile"
                preset["persona"] = "Default Host"
        else:
            day_of_year = datetime.utcnow().timetuple().tm_yday
            idx = (day_of_year * 3 + int(job_id)) % len(pool)
            preset = dict(pool[idx])

        preset["configured_video_style"] = configured_style
        if resolved_slot is not None:
            preset["daily_slot"] = resolved_slot
        preset.setdefault("visual_style", active_video_style)
        preset.setdefault("subtitle_style", active_video_style)

        if learned_prof:
            preset["name"] = learned_prof.get("name", preset["name"])
            if learned_prof.get("highlight_color"):
                preset["highlight_color"] = learned_prof["highlight_color"]
            if learned_prof.get("badge_border_rgb"):
                preset["badge_border_rgb"] = tuple(learned_prof["badge_border_rgb"])

        if VOICE_NAME and not VOICE_NAME.lower().startswith("hi-"):
            preset["voice"] = VOICE_NAME
            preset["voice_rate"] = VOICE_RATE
            preset["voice_pitch"] = VOICE_PITCH
        preset["hindi_voice"] = VOICE_NAME if (VOICE_NAME and VOICE_NAME.lower().startswith("hi-")) else "hi-IN-MadhurNeural"

        fallback_map = {
            "vox_collage": ["Gloock.ttf", "SansBold.ttf", "Impact.ttf"],
            "explainer": ["Gloock.ttf", "SansBold.ttf", "Impact.ttf"],
            "zack_3d": ["Anton.ttf", "Impact.ttf", "SansBold.ttf"],
            "saas_launch": ["ArchivoBlack.ttf", "SansBold.ttf", "Gloock.ttf"],
            "dark_cyber": ["Impact.ttf", "ArialBlack.ttf", "SansBold.ttf"],
        }
        fallbacks = fallback_map.get(active_video_style, ["Gloock.ttf", "SansBold.ttf"])
        font_path = self._resolve_font_path(str(preset.get("font_file", fallbacks[0])), fallbacks)

        preset["font_path"] = font_path
        slot_note = f" (Daily Video #{resolved_slot + 1})" if resolved_slot is not None else ""
        preset["style_summary"] = (
            f"Style: {preset['visual_style'].upper()}{slot_note} | "
            f"Voice: {preset['voice']} ({preset['voice_rate']}) | "
            f"Font: {preset['font_name']} | Theme: {preset['name']}"
        )
        return preset

style_rotator = StyleRotator()

