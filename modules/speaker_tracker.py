from __future__ import annotations

import os
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops

from modules.database import db


class SpeakerTracker:
    """
    Lightweight Active-Speaker & Character Tracker for 16:9 -> 9:16 Podcast Shorts.
    Samples frames at 2 fps via FFmpeg + Pillow to detect:
    1. Camera cuts between solo close-ups and 2-person wide shots.
    2. Horizontal face/upper-body presence (skin/contrast salience).
    3. Active talking & gesture motion energy (Left vs Center vs Right).
    Generates a clean piecewise FFmpeg crop expression that locks onto the speaking character.
    """

    SAMPLE_W = 160
    SAMPLE_H = 90
    SAMPLE_FPS = 2.0

    @staticmethod
    def _probe_video_dims(video_path: str) -> Tuple[int, int, float]:
        try:
            cmd = [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                video_path
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            vals = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            w = int(vals[0]) if len(vals) > 0 else 1920
            h = int(vals[1]) if len(vals) > 1 else 1080
            dur = float(vals[2]) if len(vals) > 2 else 45.0
            return w, h, dur
        except Exception:
            return 1920, 1080, 45.0

    def _sample_frames(self, video_path: str, ffmpeg_bin: str = "ffmpeg") -> List[Image.Image]:
        cmd = [
            ffmpeg_bin, "-v", "error",
            "-i", video_path,
            "-vf", f"fps={self.SAMPLE_FPS},scale={self.SAMPLE_W}:{self.SAMPLE_H}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        raw = res.stdout
        frame_bytes = self.SAMPLE_W * self.SAMPLE_H * 3
        frames: List[Image.Image] = []
        if frame_bytes <= 0:
            return frames
        n_frames = len(raw) // frame_bytes
        for i in range(n_frames):
            chunk = raw[i * frame_bytes:(i + 1) * frame_bytes]
            frames.append(Image.frombytes("RGB", (self.SAMPLE_W, self.SAMPLE_H), chunk))
        return frames

    @classmethod
    def _analyze_frame_salience(cls, img: Image.Image) -> List[float]:
        """Returns 16 horizontal bins of face/upper-head presence across the frame."""
        px = img.load()
        bins = [0.0] * 16
        bin_w = cls.SAMPLE_W // 16
        y0 = int(cls.SAMPLE_H * 0.10)
        y_head_end = int(cls.SAMPLE_H * 0.52)
        y1 = int(cls.SAMPLE_H * 0.66)

        for b in range(16):
            x0 = b * bin_w
            x1 = x0 + bin_w
            score = 0.0
            for y in range(y0, y1, 2):
                # Emphasize the upper head/face band; downweight lower torso & gesturing hands
                band_mult = 1.0 if y < y_head_end else 0.20
                for x in range(x0, x1, 2):
                    r, g, bl = px[x, y]
                    # Skin-tone weight (strongest indicator of a speaker's face)
                    if r > 75 and g > 40 and bl > 20 and r > g and r > bl and (r - g) > 10:
                        score += 3.5 * band_mult
                    # Mild subject contrast against dark podcast sets
                    elif (r + g + bl) > 140:
                        score += 0.20 * band_mult
            bins[b] = score
        return bins

    @classmethod
    def _analyze_motion_bins(cls, prev_img: Image.Image, curr_img: Image.Image) -> Tuple[List[float], float]:
        """Computes horizontal motion energy in the head/mouth/gesture band + full-frame diff."""
        diff = ImageChops.difference(prev_img, curr_img)
        px = diff.load()
        bins = [0.0] * 16
        bin_w = cls.SAMPLE_W // 16
        y0, y1 = int(cls.SAMPLE_H * 0.12), int(cls.SAMPLE_H * 0.72)
        total_diff = 0.0
        total_samples = 0

        for b in range(16):
            x0 = b * bin_w
            x1 = x0 + bin_w
            b_motion = 0.0
            for y in range(y0, y1, 2):
                for x in range(x0, x1, 2):
                    dr, dg, db_v = px[x, y]
                    mag = (dr + dg + db_v) / 3.0
                    total_diff += mag
                    total_samples += 1
                    if mag > 10:
                        b_motion += mag
            bins[b] = b_motion

        mean_diff = total_diff / max(1, total_samples)
        return bins, mean_diff

    def track_speaker_crop_timeline(
        self,
        video_path: str,
        persons: Optional[List[str]] = None,
        ffmpeg_bin: str = "ffmpeg"
    ) -> Dict[str, Any]:
        """
        Analyzes the video clip and returns:
        - src_w, src_h, crop_w, duration
        - timeline: list of {start, end, crop_x, side, speaker_name}
        - crop_filter: FFmpeg filter string cropping 9:16 onto the active speaker
        """
        src_w, src_h, dur = self._probe_video_dims(video_path)
        if src_w <= src_h:
            return {
                "src_w": src_w,
                "src_h": src_h,
                "crop_w": src_w,
                "duration": dur,
                "timeline": [{"start": 0.0, "end": dur, "crop_x": 0, "side": "center", "speaker_name": " & ".join(persons or [])}],
                "crop_filter": "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
            }

        crop_w = int(round(src_h * 9.0 / 16.0))
        crop_w -= crop_w % 2  # Ensure even pixel width for yuv420p
        max_x = max(0, src_w - crop_w)
        center_x = max_x // 2

        frames = self._sample_frames(video_path, ffmpeg_bin=ffmpeg_bin)
        if len(frames) < 3:
            return {
                "src_w": src_w,
                "src_h": src_h,
                "crop_w": crop_w,
                "duration": dur,
                "timeline": [{"start": 0.0, "end": dur, "crop_x": center_x, "side": "center", "speaker_name": " & ".join(persons or [])}],
                "crop_filter": f"crop={crop_w}:{src_h}:{center_x}:0,scale=1080:1920:flags=lanczos"
            }

        # Analyze presence + motion per sampled step
        salience_seq: List[List[float]] = [self._analyze_frame_salience(frames[0])]
        motion_seq: List[List[float]] = [[0.0] * 16]
        cut_indices: List[int] = [0]

        for i in range(1, len(frames)):
            salience_seq.append(self._analyze_frame_salience(frames[i]))
            m_bins, mean_diff = self._analyze_motion_bins(frames[i - 1], frames[i])
            motion_seq.append(m_bins)
            if mean_diff > 24.0 and (i - cut_indices[-1]) >= 2:
                cut_indices.append(i)
        cut_indices.append(len(frames))

        raw_segments: List[Dict[str, Any]] = []
        persons_list = [p.strip() for p in (persons or []) if p.strip()]

        def pick_speaker_label(side: str) -> str:
            if not persons_list:
                return "ACTIVE SPEAKER"
            if len(persons_list) == 1:
                return persons_list[0]
            if side == "left":
                return persons_list[0]
            if side == "right":
                return persons_list[-1]
            return " & ".join(persons_list[:2])

        # Process each camera shot between hard cuts
        for s_idx in range(len(cut_indices) - 1):
            a = cut_indices[s_idx]
            b = cut_indices[s_idx + 1]
            if b <= a:
                continue

            # Aggregate presence across shot to classify solo vs 2-person wide shot
            avg_sal = [sum(salience_seq[k][j] for k in range(a, b)) / (b - a) for j in range(16)]
            left_sal = sum(avg_sal[1:6])
            mid_sal = sum(avg_sal[5:11])
            right_sal = sum(avg_sal[10:15])

            # Check if two distinct speakers sit on Left & Right with low middle gap (wide 2-shot)
            is_two_shot = (left_sal > 20.0 and right_sal > 20.0 and (avg_sal[7] + avg_sal[8]) < 0.7 * min(left_sal, right_sal))

            if not is_two_shot:
                # Single speaker or dominant subject in this shot: threshold ambient set glow so the crop locks cleanly onto the face core
                raw_weights = [
                    avg_sal[j] + 0.35 * sum(motion_seq[k][j] for k in range(a, b)) / max(1, b - a)
                    for j in range(16)
                ]
                max_w = max(raw_weights) if raw_weights else 0.0
                weights = [max(0.0, w - 0.30 * max_w) for w in raw_weights]
                total_w = sum(weights)
                if total_w > 0:
                    centroid_bin = sum((j + 0.5) * weights[j] for j in range(16)) / total_w
                else:
                    centroid_bin = 8.0
                target_center_px = (centroid_bin / 16.0) * src_w
                cx = int(max(0, min(max_x, round(target_center_px - crop_w / 2.0))))
                cx -= cx % 2
                side = "left" if centroid_bin < 5.8 else ("right" if centroid_bin > 10.2 else "center")
                raw_segments.append({
                    "start": round(a / self.SAMPLE_FPS, 2),
                    "end": round(b / self.SAMPLE_FPS, 2),
                    "crop_x": cx,
                    "side": side,
                    "speaker_name": pick_speaker_label(side)
                })
            else:
                # Wide 2-shot: slice into ~2.0s speaking turns and lock onto whichever person has active talking motion!
                turn_step = max(3, int(2.0 * self.SAMPLE_FPS))
                last_side = None
                for t_a in range(a, b, turn_step):
                    t_b = min(b, t_a + turn_step)
                    l_mot = sum(sum(motion_seq[k][1:6]) for k in range(t_a, t_b))
                    r_mot = sum(sum(motion_seq[k][10:15]) for k in range(t_a, t_b))

                    # Hysteresis so camera doesn't ping-pong on tiny noise
                    if last_side == "left" and r_mot < l_mot * 1.25:
                        side = "left"
                    elif last_side == "right" and l_mot < r_mot * 1.25:
                        side = "right"
                    else:
                        side = "left" if l_mot >= r_mot else "right"
                    last_side = side

                    # Compute exact speaker centroid on chosen side
                    sal_slice = avg_sal[1:6] if side == "left" else avg_sal[10:15]
                    idx_offset = 1 if side == "left" else 10
                    s_sum = sum(sal_slice)
                    if s_sum > 0:
                        c_bin = sum((idx_offset + j + 0.5) * sal_slice[j] for j in range(len(sal_slice))) / s_sum
                    else:
                        c_bin = 3.5 if side == "left" else 12.5
                    cx = int(max(0, min(max_x, round((c_bin / 16.0) * src_w - crop_w / 2.0))))
                    cx -= cx % 2
                    raw_segments.append({
                        "start": round(t_a / self.SAMPLE_FPS, 2),
                        "end": round(t_b / self.SAMPLE_FPS, 2),
                        "crop_x": cx,
                        "side": side,
                        "speaker_name": pick_speaker_label(side)
                    })

        # Merge consecutive segments with near-identical crop_x (< 48px)
        merged: List[Dict[str, Any]] = []
        for seg in raw_segments:
            if merged and abs(merged[-1]["crop_x"] - seg["crop_x"]) < 48:
                merged[-1]["end"] = seg["end"]
            else:
                merged.append(dict(seg))

        if not merged:
            merged = [{"start": 0.0, "end": dur, "crop_x": center_x, "side": "center", "speaker_name": pick_speaker_label("center")}]
        merged[0]["start"] = 0.0
        merged[-1]["end"] = max(merged[-1]["end"], dur)

        # Build FFmpeg piecewise crop expression
        if len(merged) == 1:
            crop_expr = str(merged[0]["crop_x"])
        else:
            expr = str(merged[-1]["crop_x"])
            for seg in reversed(merged[:-1]):
                expr = f"if(lt(t,{seg['end']:.2f}),{seg['crop_x']},{expr})"
            crop_expr = expr

        crop_filter = f"crop={crop_w}:{src_h}:x='{crop_expr}':y=0,scale=1080:1920:flags=lanczos"
        db.log("INFO", "SpeakerTracker", f"Tracked {len(merged)} active-speaker segment(s) across {dur:.1f}s clip ({src_w}x{src_h} -> 1080x1920)")
        return {
            "src_w": src_w,
            "src_h": src_h,
            "crop_w": crop_w,
            "duration": dur,
            "timeline": merged,
            "crop_filter": crop_filter
        }


speaker_tracker = SpeakerTracker()
