import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image

from config import ASSETS_DIR, BASE_DIR, CACHE_DIR
from modules.database import db

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    np = None
    HAS_NUMPY = False

STYLES_DIR = ASSETS_DIR / "styles"
REFS_DIR = CACHE_DIR / "refs"
LEARNED_STYLES_FILE = STYLES_DIR / "learned_styles.json"

for _d in (STYLES_DIR, REFS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _find_tool(name: str) -> str:
    hit = shutil.which(name)
    if hit:
        return hit
    import glob
    winget = glob.glob(
        os.path.expanduser(rf"~\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\{name}.exe")
    )
    candidates = [
        str(BASE_DIR / "node_modules" / "ffmpeg-static" / name),
        f"/usr/bin/{name}",
        f"/usr/local/bin/{name}",
    ] + winget
    for c in candidates:
        if os.path.exists(c):
            return c
    return name


class ReferenceStyleAnalyzer:
    """
    Implements the reference-study + STYLE_BIBLE.md + /plan + /learn workflow:
    - Inspects any local video or downloadable URL using FFmpeg scene-cut detection & ffprobe
    - Builds a 3x3 contact sheet, measures visual cadence & loudness
    - Emits a structured STYLE_BIBLE_<slug>.md and saves the style permanently for reuse
    - Generates pre-render shot-by-shot JSON storyboards (`plan_<job_id>.json`) before rendering
    """

    def __init__(self):
        self.ffmpeg_bin = _find_tool("ffmpeg")
        self.ffprobe_bin = _find_tool("ffprobe")
        self.ytdlp_bin = shutil.which("yt-dlp") or "yt-dlp"

    def get_style_bible(self, visual_style: str) -> str:
        """Loads the Markdown STYLE_BIBLE for `visual_style` if present."""
        slug = re.sub(r"[^a-z0-9_-]", "", (visual_style or "vox_collage").lower())
        path = STYLES_DIR / f"STYLE_BIBLE_{slug}.md"
        if path.exists():
            return path.read_text(encoding="utf-8")
        return ""

    def load_learned_styles(self) -> Dict[str, Dict[str, Any]]:
        if not LEARNED_STYLES_FILE.exists():
            return {}
        try:
            return json.loads(LEARNED_STYLES_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save_learned_style(self, slug: str, profile: Dict[str, Any]) -> Dict[str, Any]:
        clean_slug = re.sub(r"[^a-z0-9_]", "_", (slug or "custom_style").lower()).strip("_") or "custom_style"
        data = self.load_learned_styles()
        data[clean_slug] = profile
        LEARNED_STYLES_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return profile

    def _download_reference_if_url(self, source: str, slug: str) -> Path:
        raw = (source or "").strip()
        if not re.match(r"^https?://", raw, flags=re.IGNORECASE):
            p = Path(raw).expanduser()
            if not p.exists():
                raise FileNotFoundError(f"Reference video not found: {raw}")
            return p

        out_tpl = str(REFS_DIR / f"ref_{slug}.%(ext)s")
        target_mp4 = REFS_DIR / f"ref_{slug}.mp4"
        if target_mp4.exists() and target_mp4.stat().st_size > 10_000:
            return target_mp4

        cmd = [
            self.ytdlp_bin,
            "-f", "mp4[height<=720]/best[ext=mp4]/best",
            "--no-playlist",
            "-o", out_tpl,
            raw,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            raise RuntimeError(f"Could not download reference URL via yt-dlp: {res.stderr[-240:]}")

        matches = sorted(REFS_DIR.glob(f"ref_{slug}.*"), key=lambda x: x.stat().st_size, reverse=True)
        if not matches:
            raise FileNotFoundError("yt-dlp completed but produced no local reference file.")
        return matches[0]

    def _probe_video(self, video_path: Path) -> Dict[str, Any]:
        cmd = [
            self.ffprobe_bin, "-v", "error",
            "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate",
            "-of", "json",
            str(video_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        info = json.loads(proc.stdout or "{}")
        fmt = info.get("format", {})
        streams = info.get("streams", [])
        vstream = next((s for s in streams if s.get("codec_type") == "video"), {})
        astream = next((s for s in streams if s.get("codec_type") == "audio"), {})

        fps = 30.0
        rate_str = str(vstream.get("r_frame_rate") or "30/1")
        if "/" in rate_str:
            num, den = rate_str.split("/", 1)
            try:
                fps = round(float(num) / max(1.0, float(den)), 2)
            except Exception:
                fps = 30.0

        return {
            "duration": round(float(fmt.get("duration") or 0.0), 2),
            "size_bytes": int(fmt.get("size") or 0),
            "width": int(vstream.get("width") or 0),
            "height": int(vstream.get("height") or 0),
            "fps": fps,
            "vcodec": vstream.get("codec_name", ""),
            "acodec": astream.get("codec_name", ""),
            "sample_rate": int(astream.get("sample_rate") or 0),
        }

    def _detect_scene_cuts(self, video_path: Path, threshold: float = 0.28) -> List[float]:
        cmd = [
            self.ffmpeg_bin, "-v", "info",
            "-i", str(video_path),
            "-vf", f"select='gt(scene,{threshold})',showinfo",
            "-f", "null", "-",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        cuts: List[float] = [0.0]
        for line in (proc.stderr or "").splitlines():
            m = re.search(r"pts_time:([\d\.]+)", line)
            if m:
                t = round(float(m.group(1)), 2)
                if t - cuts[-1] >= 0.4:
                    cuts.append(t)
        return cuts

    def _measure_lufs(self, video_path: Path) -> Dict[str, Optional[float]]:
        cmd = [
            self.ffmpeg_bin, "-v", "info",
            "-i", str(video_path),
            "-af", "ebur128=peak=true",
            "-f", "null", "-",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        stderr = proc.stderr or ""
        lufs_m = re.findall(r"I:\s*(-?[\d\.]+)\s*LUFS", stderr)
        tp_m = re.findall(r"Peak:\s*(-?[\d\.]+)\s*dBFS", stderr)
        return {
            "integrated_lufs": float(lufs_m[-1]) if lufs_m else None,
            "true_peak_db": float(tp_m[-1]) if tp_m else None,
        }

    def _measure_audio_pacing(self, video_path: Path) -> Dict[str, Any]:
        """
        Extracts speech-band (120-3800 Hz bandpass) pause statistics using FFmpeg silencedetect
        (from ffmpeg-skill pacing.py) so /learn records natural pause & breath rhythm into STYLE_BIBLE.
        """
        cmd = [
            self.ffmpeg_bin, "-v", "info",
            "-i", str(video_path),
            "-vn",
            "-af", "highpass=f=120,lowpass=f=3800,silencedetect=n=-38dB:d=0.05",
            "-f", "null", "-",
        ]
        pauses_ms: List[float] = []
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            for match in re.findall(r"silence_duration:\s*([\d\.]+)", proc.stderr or ""):
                ms = float(match) * 1000.0
                if 45.0 <= ms <= 2500.0:
                    pauses_ms.append(round(ms, 1))
        except Exception:
            pauses_ms = []

        if not pauses_ms:
            return {
                "pause_count": 0,
                "median_pause_ms": 110.0,
                "p95_pause_ms": 220.0,
                "target_keep_silence_ms": 110,
                "max_keep_silence_ms": 220,
                "recommended_profile": "sns-short",
            }

        s_pauses = sorted(pauses_ms)
        median_ms = round(s_pauses[len(s_pauses) // 2], 1)
        p95_idx = min(len(s_pauses) - 1, int(round(0.95 * (len(s_pauses) - 1))))
        p95_ms = round(s_pauses[p95_idx], 1)

        if median_ms <= 165.0:
            rec_profile = "sns-short"
        elif median_ms <= 340.0:
            rec_profile = "youtube-talk"
        else:
            rec_profile = "podcast-natural"

        return {
            "pause_count": len(s_pauses),
            "median_pause_ms": median_ms,
            "p95_pause_ms": p95_ms,
            "target_keep_silence_ms": int(max(60, min(500, round(median_ms)))),
            "max_keep_silence_ms": int(max(140, min(900, round(p95_ms)))),
            "recommended_profile": rec_profile,
        }

    def _generate_contact_sheet(self, video_path: Path, out_img: Path, duration: float) -> Dict[str, Any]:
        fps_sample = max(0.08, 9.0 / max(1.0, duration or 12.0))
        cmd = [
            self.ffmpeg_bin, "-y",
            "-i", str(video_path),
            "-vf", f"fps={fps_sample:.4f},scale=360:-2,tile=3x3",
            "-frames:v", "1",
            str(out_img),
        ]
        subprocess.run(cmd, capture_output=True, check=True, timeout=60)

        avg_luma = 128.0
        dominant_rgb = (24, 24, 27)
        accent_rgb = (56, 189, 248)
        if out_img.exists():
            im = Image.open(out_img).convert("RGB")
            if HAS_NUMPY:
                arr = np.asarray(im, dtype=np.float32)
                avg_luma = float(np.mean(0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]))
                med = np.median(arr.reshape(-1, 3), axis=0)
                dominant_rgb = tuple(int(c) for c in med)
                sat = np.max(arr, axis=2) - np.min(arr, axis=2)
                vivid = arr[sat > 55]
                if len(vivid) > 20:
                    acc = np.mean(vivid, axis=0)
                    accent_rgb = tuple(int(c) for c in acc)
        return {
            "contact_sheet": str(out_img),
            "avg_luminance": round(avg_luma, 1),
            "tone": "light_editorial" if avg_luma >= 145.0 else "dark_studio",
            "dominant_rgb": dominant_rgb,
            "accent_rgb": accent_rgb,
        }

    def _map_base_engine(self, sheet_info: Dict[str, Any], avg_beat_sec: float, slug: str) -> str:
        low = (slug or "").lower()
        if "vox" in low or "map" in low or "documentary" in low:
            return "vox_collage"
        if "explainer" in low or "board" in low or "whiteboard" in low:
            return "explainer"
        if "saas" in low or "launch" in low or "ui" in low:
            return "saas_launch"
        if "zack" in low or "3d" in low or "xray" in low or "zelva" in low:
            return "zack_3d"
        if sheet_info.get("tone") == "light_editorial":
            return "vox_collage" if avg_beat_sec <= 3.9 else "explainer"
        return "saas_launch" if avg_beat_sec <= 2.7 else "zack_3d"

    def analyze_reference_video(
        self,
        source: str,
        style_slug: str,
        base_style_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Full reference study pipeline (`watch` + `rea-video` pattern):
        1. Resolve local file or download URL
        2. Probe stream specs, detect scene cuts, measure integrated LUFS, render 3x3 sheet
        3. Write STYLE_BIBLE_<slug>.md and register learned style in learned_styles.json
        """
        clean_slug = re.sub(r"[^a-z0-9_]", "_", (style_slug or "learned_style").lower()).strip("_") or "learned_style"
        video_path = self._download_reference_if_url(source, clean_slug)
        probe = self._probe_video(video_path)
        cuts = self._detect_scene_cuts(video_path)
        lufs_info = self._measure_lufs(video_path)
        pacing_info = self._measure_audio_pacing(video_path)
        sheet_path = REFS_DIR / f"sheet_{clean_slug}.jpg"
        sheet_info = self._generate_contact_sheet(video_path, sheet_path, probe.get("duration", 10.0))

        dur = max(1.0, float(probe.get("duration") or 10.0))
        num_cuts = max(1, len(cuts))
        avg_beat = round(dur / num_cuts, 2)

        resolved_base = (base_style_override or "").strip().lower()
        if resolved_base not in ("vox_collage", "explainer", "zack_3d", "saas_launch", "dark_cyber"):
            resolved_base = self._map_base_engine(sheet_info, avg_beat, clean_slug)

        acc = sheet_info["accent_rgb"]
        ass_bgr = f"&H00{acc[2]:02X}{acc[1]:02X}{acc[0]:02X}&"
        bible_path = STYLES_DIR / f"STYLE_BIBLE_{clean_slug}.md"
        bible_md = f"""# Style Bible: {clean_slug.replace('_', ' ').title()} (Learned Reference)

- **Analyzed Source**: `{video_path.name}`
- **Generated**: {datetime.utcnow().isoformat()}Z
- **Mapped Render Engine**: `{resolved_base}`
- **Contact Sheet**: `{sheet_path.name}`

## 1. Visual Beat Cadence
- **Duration**: {dur}s | **Resolution**: {probe['width']}x{probe['height']} | **FPS**: {probe['fps']}
- **Detected Scene Cuts**: {num_cuts} (`avg {avg_beat}s` per beat)
- **Cut Timestamps (s)**: {cuts[:16]}

## 2. Lighting & Palette Profile
- **Luminance Profile**: `{sheet_info['tone']}` (Mean Luma: {sheet_info['avg_luminance']}/255)
- **Dominant Surface RGB**: `{sheet_info['dominant_rgb']}`
- **Vivid Accent RGB**: `{acc}` (`ASS {ass_bgr}`)

## 3. Audio Grammar, Pacing & Mixing Target
- **Reference Loudness**: {lufs_info.get('integrated_lufs')} LUFS (Peak: {lufs_info.get('true_peak_db')} dBFS)
- **Speech-Band Pauses (120-3800 Hz)**: {pacing_info['pause_count']} breaths (median `{pacing_info['median_pause_ms']}ms`, p95 `{pacing_info['p95_pause_ms']}ms`)
- **Recommended Pacing Profile**: `{pacing_info['recommended_profile']}` (`target={pacing_info['target_keep_silence_ms']}ms`, `max={pacing_info['max_keep_silence_ms']}ms`)
- **Pipeline Mastering Target**: `-14.0 LUFS`, `-1.5 dBTP`, `deesser=i=0.4`, `-1 dBFS` soft limiter, `sidechaingate` ducked sub-bed + `320ms` pre-climax hard silence drop before reveal impact.
"""
        bible_path.write_text(bible_md, encoding="utf-8")

        profile = {
            "slug": clean_slug,
            "name": f"Learned • {clean_slug.replace('_', ' ').title()}",
            "base_style": resolved_base,
            "avg_beat_sec": avg_beat,
            "tone": sheet_info["tone"],
            "highlight_color": ass_bgr,
            "badge_border_rgb": [acc[0], acc[1], acc[2], 240],
            "bible_path": str(bible_path),
            "contact_sheet": str(sheet_path),
            "lufs": lufs_info.get("integrated_lufs"),
            "fps": probe["fps"],
            "pacing_profile": pacing_info["recommended_profile"],
            "audio_pacing": pacing_info,
        }
        self.save_learned_style(clean_slug, profile)
        db.log(
            "INFO",
            "StyleAnalyzer",
            f"Learned style '{clean_slug}' -> engine={resolved_base}, {avg_beat}s/cut, pacing={pacing_info['recommended_profile']}, saved STYLE_BIBLE_{clean_slug}.md",
        )
        return profile

    def create_shot_plan(
        self,
        job_id: int,
        title: str,
        script_text: str,
        visual_style: str,
        duration: float,
    ) -> Dict[str, Any]:
        """
        Pre-render /plan storyboard step: creates a shot-by-shot JSON plan with beat timings,
        camera motion intent, audio reveal drops, and active Style Bible metadata.
        """
        sentences = [s.strip() for s in re.split(r"[.!?।]+", script_text or "") if len(s.strip()) > 3]
        if not sentences:
            sentences = [title or "Visual breakdown"]

        total_chars = sum(max(8, len(s)) for s in sentences)
        shots: List[Dict[str, Any]] = []
        cur_t = 0.0
        for i, s in enumerate(sentences):
            frac = max(8, len(s)) / float(total_chars)
            seg_d = max(2.2, round(duration * frac, 2))
            end_t = round(min(duration, cur_t + seg_d), 2) if i < len(sentences) - 1 else round(duration, 2)
            low = s.lower()
            is_reveal = any(k in low for k in ("secret", "turns out", "here is how", "instead", "truth is", "wild part", "twist", "reveal"))
            shots.append({
                "shot": i + 1,
                "start": round(cur_t, 2),
                "end": end_t,
                "beat_type": "climax_reveal" if is_reveal else ("hook" if i == 0 else ("outro" if i == len(sentences) - 1 else "explanation")),
                "hard_silence_before": bool(is_reveal or i == len(sentences) // 2),
                "line_preview": s[:90],
            })
            cur_t = end_t

        plan = {
            "job_id": job_id,
            "title": title,
            "visual_style": visual_style,
            "duration": round(duration, 2),
            "bible_loaded": bool(self.get_style_bible(visual_style)),
            "shot_count": len(shots),
            "shots": shots,
            "created_at": datetime.utcnow().isoformat() + "Z",
        }
        plan_path = CACHE_DIR / f"plan_{job_id}.json"
        plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
        return plan


style_analyzer = ReferenceStyleAnalyzer()
