import math
import random
import struct
import wave
from pathlib import Path
from typing import Dict, List, Any, Optional
from config import AUDIO_SFX_DIR


SAMPLE_RATE = 44100


def _write_wav(path: Path, samples: List[float]) -> str:
    """Writes mono 16-bit PCM WAV samples clamped cleanly to [-1.0, 1.0]."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            clamped = max(-0.98, min(0.98, s))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(frames))
    return str(path)


def _synth_paper_flip(seed: int = 11) -> List[float]:
    """Crisp short 1960s paper page-turn / magazine cutout rustle (~160ms)."""
    rng = random.Random(seed)
    dur = 0.16
    n = int(SAMPLE_RATE * dur)
    out = []
    lp1 = 0.0
    lp2 = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.sin(min(1.0, t / 0.025) * math.pi * 0.5) * math.exp(-t * 16.0)
        flutter = 0.75 + 0.25 * math.sin(2.0 * math.pi * 38.0 * t)
        white = rng.uniform(-1.0, 1.0)
        lp1 = 0.65 * lp1 + 0.35 * white
        hp = white - lp1
        lp2 = 0.35 * lp2 + 0.65 * hp
        out.append(lp2 * env * flutter * 0.55)
    return out


def _synth_stamp_thud(seed: int = 23) -> List[float]:
    """Tactile wooden ink-stamp thud (~140ms)."""
    rng = random.Random(seed)
    dur = 0.14
    n = int(SAMPLE_RATE * dur)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 62.0 + 105.0 * math.exp(-t * 36.0)
        body = math.sin(2.0 * math.pi * freq * t) * math.exp(-t * 24.0)
        click = rng.uniform(-1.0, 1.0) * math.exp(-t * 95.0) * 0.35
        out.append((body * 0.65 + click) * 0.6)
    return out


def _synth_shutter_click(seed: int = 37) -> List[float]:
    """Vintage mechanical press camera shutter click (~90ms)."""
    rng = random.Random(seed)
    dur = 0.09
    n = int(SAMPLE_RATE * dur)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env1 = math.exp(-t * 120.0)
        env2 = math.exp(-max(0.0, t - 0.028) * 140.0) if t >= 0.028 else 0.0
        noise = rng.uniform(-1.0, 1.0)
        tone = math.sin(2.0 * math.pi * 1850.0 * t)
        out.append((noise * 0.45 + tone * 0.35) * (env1 + 0.7 * env2) * 0.5)
    return out


def _synth_marker_swipe(seed: int = 41) -> List[float]:
    """Felt-tip marker highlighter swipe across paper (~180ms)."""
    rng = random.Random(seed)
    dur = 0.18
    n = int(SAMPLE_RATE * dur)
    out = []
    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.sin(math.pi * min(1.0, t / dur))
        white = rng.uniform(-1.0, 1.0)
        lp = 0.80 * lp + 0.20 * white
        raspy = (white - lp) * 0.6 + lp * 0.4
        out.append(raspy * env * 0.32)
    return out


def _synth_bass_impact(seed: int = 51) -> List[float]:
    """Warm documentary sub-bass hook drop (~240ms)."""
    rng = random.Random(seed)
    dur = 0.24
    n = int(SAMPLE_RATE * dur)
    out = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 44.0 + 78.0 * math.exp(-t * 22.0)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        env = math.sin(min(1.0, t / 0.012) * math.pi * 0.5) * math.exp(-t * 11.5)
        sub = math.sin(phase)
        snap = rng.uniform(-1.0, 1.0) * math.exp(-t * 85.0) * 0.18
        out.append((sub * 0.75 + snap) * env * 0.65)
    return out


def _synth_riser_swell(seed: int = 61) -> List[float]:
    """Gentle breathy tension swell leading across a pre-reveal pause (~360ms)."""
    rng = random.Random(seed)
    dur = 0.36
    n = int(SAMPLE_RATE * dur)
    out = []
    lp = 0.0
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        p = t / dur
        env = (p ** 1.6) * (1.0 if p < 0.88 else (1.0 - p) / 0.12)
        freq = 180.0 + 340.0 * p
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        white = rng.uniform(-1.0, 1.0)
        lp = 0.78 * lp + 0.22 * white
        breath = (white - lp) * 0.55
        out.append((breath + math.sin(phase) * 0.25) * env * 0.42)
    return out


def _synth_reaction_pop(seed: int = 71) -> List[float]:
    """Crisp warm conversational pop on surprise/reaction cues (~75ms)."""
    dur = 0.075
    n = int(SAMPLE_RATE * dur)
    out = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        p = t / dur
        freq = 320.0 + 380.0 * (1.0 - math.exp(-p * 5.0))
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        env = math.sin(min(1.0, t / 0.008) * math.pi * 0.5) * math.exp(-t * 42.0)
        out.append(math.sin(phase) * env * 0.52)
    return out


def _synth_whoosh_air(seed: int = 81) -> List[float]:
    """Smooth warm air transition whoosh across beat pivots (~220ms)."""
    rng = random.Random(seed)
    dur = 0.22
    n = int(SAMPLE_RATE * dur)
    out = []
    lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        p = t / dur
        env = math.sin(math.pi * p) ** 1.3
        alpha = 0.15 + 0.45 * math.sin(math.pi * p)
        white = rng.uniform(-1.0, 1.0)
        lp = (1.0 - alpha) * lp + alpha * white
        out.append(lp * env * 0.48)
    return out


def _synth_chime_ding(seed: int = 91) -> List[float]:
    """Subtle warm editorial bell ding on milestone stats (~210ms)."""
    dur = 0.21
    n = int(SAMPLE_RATE * dur)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.sin(min(1.0, t / 0.006) * math.pi * 0.5) * math.exp(-t * 16.0)
        tone = 0.7 * math.sin(2.0 * math.pi * 880.0 * t) + 0.3 * math.sin(2.0 * math.pi * 1320.0 * t)
        out.append(tone * env * 0.36)
    return out


def _synth_sub_bed(seed: int = 105) -> List[float]:
    """
    Warm 10-second loopable documentary sub-bass tension bed (~55Hz + subtle 110Hz harmonic)
    layered with whisper-quiet low-passed studio room tone (< 0.012) so natural voice pauses
    sound live and cohesive instead of sterile digital silence.
    """
    rng = random.Random(seed)
    dur = 10.0
    n = int(SAMPLE_RATE * dur)
    fade_n = int(SAMPLE_RATE * 0.25)
    out = []
    room_lp = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        # Subtle slow pulse envelope + integer harmonic counts for seamless looping
        pulse = 0.72 + 0.28 * math.sin(2.0 * math.pi * 0.5 * t)
        sub = 0.72 * math.sin(2.0 * math.pi * 55.0 * t) + 0.28 * math.sin(2.0 * math.pi * 110.0 * t)
        room_lp = 0.92 * room_lp + 0.08 * rng.uniform(-1.0, 1.0)
        edge = 1.0
        if i < fade_n:
            edge = i / float(fade_n)
        elif i > n - fade_n:
            edge = max(0.0, (n - i) / float(fade_n))
        sample = (sub * pulse * 0.26 + room_lp * 0.012) * edge
        out.append(sample)
    return out


class VoxSFXEngine:
    """Manages cached pure-Python Foley, sub-bass bed & vocal-reaction WAV effects."""

    def __init__(self, sfx_dir: Path = AUDIO_SFX_DIR):
        self.sfx_dir = Path(sfx_dir)
        self.sfx_files: Dict[str, Path] = {
            "paper_flip": self.sfx_dir / "vox_paper_flip.wav",
            "stamp_thud": self.sfx_dir / "vox_stamp_thud.wav",
            "shutter_click": self.sfx_dir / "vox_shutter_click.wav",
            "marker_swipe": self.sfx_dir / "vox_marker_swipe.wav",
            "bass_impact": self.sfx_dir / "vox_bass_impact.wav",
            "riser_swell": self.sfx_dir / "vox_riser_swell.wav",
            "reaction_pop": self.sfx_dir / "vox_reaction_pop.wav",
            "whoosh_air": self.sfx_dir / "vox_whoosh_air.wav",
            "chime_ding": self.sfx_dir / "vox_chime_ding.wav",
        }
        self.sub_bed_file: Path = self.sfx_dir / "vox_sub_bed.wav"

    def get_sub_bed_path(self) -> str:
        """Ensures and returns the path to the warm continuous documentary sub-bass + room-tone loop WAV."""
        needs_regen = (
            not self.sub_bed_file.exists()
            or self.sub_bed_file.stat().st_size < 1024
            or self.sub_bed_file.stat().st_mtime < Path(__file__).stat().st_mtime
        )
        if needs_regen:
            _write_wav(self.sub_bed_file, _synth_sub_bed())
        return str(self.sub_bed_file)

    @staticmethod
    def extract_silence_windows(voice_cues: Optional[List[Dict[str, Any]]]) -> List[tuple]:
        """Returns clean `(start_sec, end_sec)` intervals for pre-climax hard silence drops."""
        windows = []
        for vc in (voice_cues or []):
            if vc.get("cue") == "hard_silence":
                s = max(0.0, float(vc.get("time", 0.0)))
                e = max(s + 0.05, float(vc.get("end", s + 0.28)))
                windows.append((round(s, 3), round(e, 3)))
        return windows

    def ensure_sfx_assets(self) -> Dict[str, str]:
        """Generates any missing Foley & vocal-reaction WAV files into assets/audio/."""
        generators = {
            "paper_flip": _synth_paper_flip,
            "stamp_thud": _synth_stamp_thud,
            "shutter_click": _synth_shutter_click,
            "marker_swipe": _synth_marker_swipe,
            "bass_impact": _synth_bass_impact,
            "riser_swell": _synth_riser_swell,
            "reaction_pop": _synth_reaction_pop,
            "whoosh_air": _synth_whoosh_air,
            "chime_ding": _synth_chime_ding,
        }
        paths: Dict[str, str] = {}
        for name, target_path in self.sfx_files.items():
            if not target_path.exists() or target_path.stat().st_size < 128:
                _write_wav(target_path, generators[name]())
            paths[name] = str(target_path)
        return paths

    def plan_sfx_cues(
        self,
        timeline: List[Dict[str, Any]],
        voice_cues: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """
        Combines scene-transition Foley cues and vocal reaction/pause SFX cues,
        spaced cleanly to keep narration crisp and uncluttered.
        """
        sfx_paths = self.ensure_sfx_assets()
        scene_sfx_map = {
            "paper_city": ("paper_flip", 0.20),
            "travel_map": ("marker_swipe", 0.18),
            "ruler_chart": ("paper_flip", 0.18),
            "newspaper_desk": ("stamp_thud", 0.24),
            "metric_rings": ("marker_swipe", 0.17),
            "archival_clipping": ("shutter_click", 0.18),
            "editorial_finale": ("stamp_thud", 0.20),
            # Explainer continuous paper-board scenes
            "stat_callout": ("chime_ding", 0.19),
            "before_after": ("marker_swipe", 0.21),
            "flow_diagram": ("whoosh_air", 0.19),
            "terminal_card": ("reaction_pop", 0.22),
            "timeline_nodes": ("marker_swipe", 0.20),
            "highlight_quote": ("paper_flip", 0.18),
            "takeaway_board": ("stamp_thud", 0.20),
            # Zack D. 3D X-Ray studio scenes
            "xray_cross_section": ("whoosh_air", 0.22),
            "peel_cutaway": ("shutter_click", 0.20),
            "energy_conduit": ("riser_swell", 0.19),
            "hud_anatomy": ("reaction_pop", 0.20),
            "pressure_chamber": ("bass_impact", 0.24),
            "climax_overload": ("bass_impact", 0.28),
            "lockdown_finale": ("stamp_thud", 0.22),
            # SaaS Launch motion scenes
            "hero_bento": ("reaction_pop", 0.22),
            "metrics_velocity": ("chime_ding", 0.20),
            "feature_toggle": ("reaction_pop", 0.24),
            "split_code_preview": ("whoosh_air", 0.18),
            "architecture_stack": ("marker_swipe", 0.18),
            "benchmark_race": ("chime_ding", 0.21),
            "launch_cta": ("stamp_thud", 0.22),
        }
        voice_volume_map = {
            "bass_impact": 0.28,
            "riser_swell": 0.22,
            "reaction_pop": 0.24,
            "whoosh_air": 0.18,
            "chime_ding": 0.18,
        }

        raw_cues: List[Dict[str, Any]] = []

        # 1. Vocal reaction / pause / reveal cues (higher priority)
        for vc in (voice_cues or []):
            cue_key = vc.get("cue")
            if cue_key in sfx_paths:
                raw_cues.append({
                    "path": sfx_paths[cue_key],
                    "time": round(max(0.0, float(vc.get("time", 0.0))), 3),
                    "volume": voice_volume_map.get(cue_key, 0.20),
                    "priority": 2,
                })

        # 2. Scene cut paper/desk Foley cues
        for idx, block in enumerate(timeline or []):
            scene_name = block.get("scene", "paper_city")
            sfx_key, volume = scene_sfx_map.get(scene_name, ("paper_flip", 0.18))
            start_sec = float(block.get("start", 0.0))
            if scene_name == "newspaper_desk" and idx > 0:
                raw_cues.append({
                    "path": sfx_paths["paper_flip"],
                    "time": round(start_sec, 3),
                    "volume": 0.16,
                    "priority": 1,
                })
                raw_cues.append({
                    "path": sfx_paths["stamp_thud"],
                    "time": round(start_sec + 0.35, 3),
                    "volume": volume,
                    "priority": 1,
                })
            else:
                raw_cues.append({
                    "path": sfx_paths[sfx_key],
                    "time": round(start_sec, 3),
                    "volume": volume,
                    "priority": 1,
                })

        # Sort and thin overlapping cues (< 0.42s apart) preferring vocal reaction cues
        raw_cues.sort(key=lambda c: (c["time"], -c.get("priority", 1)))
        filtered: List[Dict[str, Any]] = []
        for cue in raw_cues:
            if not filtered or (cue["time"] - filtered[-1]["time"]) >= 0.42:
                filtered.append({"path": cue["path"], "time": cue["time"], "volume": cue["volume"]})
            elif cue.get("priority", 1) > 1 and (cue["time"] - filtered[-1]["time"]) < 0.42:
                # Replace lower-priority scene cue when a vocal reaction hits at the exact same moment
                filtered[-1] = {"path": cue["path"], "time": cue["time"], "volume": cue["volume"]}
            if len(filtered) >= 14:
                break

        return filtered


vox_sfx_engine = VoxSFXEngine()
