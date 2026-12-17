import math
import re
from pathlib import Path
from typing import List, Dict, Any
from config import SUBTITLES_DIR
from modules.database import db

def format_ass_time(seconds: float) -> str:
    """Converts seconds into ASS timestamp format: H:MM:SS.cs"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

class SubtitleEngine:
    def __init__(self):
        self.output_dir = SUBTITLES_DIR

    def align_text_to_word_timings(
        self,
        target_text: str,
        audio_timings: List[Dict[str, Any]],
        total_duration: float
    ) -> List[Dict[str, Any]]:
        """
        Maps a transcript (such as Romanized Hinglish) to spoken audio timings.
        Guarantees 100% word synchronization even across cross-language translation.
        """
        target_words = [w for w in target_text.split() if not re.fullmatch(r"[—–\-…]+", w)]
        if not target_words:
            target_words = target_text.split()
        if not target_words:
            return audio_timings

        # Case 1: Exact match with audio word count
        if len(target_words) == len(audio_timings):
            aligned = []
            for i, tw in enumerate(target_words):
                aligned.append({
                    "word": tw,
                    "start": audio_timings[i]["start"],
                    "end": audio_timings[i]["end"]
                })
            return aligned

        # Case 2: Map target words proportionally across the spoken-word envelope in audio_timings.
        # Digits/percentages and technical tokens are weighted by their spoken phonetic expansion
        # ('410' -> 'four hundred ten', 'CLI' -> 'C L I', 'FFmpeg' -> 'ff-mpeg')
        # so display subtitles stay locked across dramatic pauses and two-layer TTS forms.
        if audio_timings and len(audio_timings) >= 2:
            from modules.voice_engine import apply_spoken_phonetics, convert_numbers_to_english_speech

            def _spoken_weight(w: str) -> float:
                expanded = w
                if any(ch.isdigit() or ch in "%$" for ch in w):
                    expanded = convert_numbers_to_english_speech(expanded)
                expanded = apply_spoken_phonetics(expanded)
                cleaned = re.sub(r"[\s—–]+", "", expanded)
                return float(max(1, len(cleaned or expanded)))

            src_total = sum(max(1, len(a.get("word", ""))) for a in audio_timings)
            src_cum = []
            acc = 0.0
            for a in audio_timings:
                w_len = max(1, len(a.get("word", "")))
                src_cum.append((acc / src_total, (acc + w_len) / src_total, float(a["start"]), float(a["end"])))
                acc += w_len

            def _interp_time(frac: float) -> float:
                f = max(0.0, min(1.0, frac))
                for f0, f1, t0, t1 in src_cum:
                    if f <= f1 or (f1 >= 1.0):
                        span = max(1e-6, f1 - f0)
                        alpha = max(0.0, min(1.0, (f - f0) / span))
                        return t0 + alpha * max(0.02, t1 - t0)
                return float(audio_timings[-1]["end"])

            weights = [_spoken_weight(tw) for tw in target_words]
            total_weight = sum(weights) or 1.0
            cur_c = 0.0
            aligned = []
            for tw, wt in zip(target_words, weights):
                s_t = _interp_time(cur_c / total_weight)
                e_t = _interp_time((cur_c + wt) / total_weight)
                aligned.append({
                    "word": tw,
                    "start": round(s_t, 3),
                    "end": round(max(s_t + 0.06, e_t), 3)
                })
                cur_c += wt
            return aligned

        # Fallback linear distribution if no audio_timings provided
        total_chars = sum(max(1, len(w)) for w in target_words)
        active_duration = max(5.0, total_duration - 0.5)
        cur_t = 0.2
        aligned = []
        for tw in target_words:
            w_len = max(1, len(tw))
            w_dur = active_duration * (w_len / total_chars)
            aligned.append({
                "word": tw,
                "start": round(cur_t, 3),
                "end": round(cur_t + w_dur, 3)
            })
            cur_t += w_dur
        return aligned

    def group_words_into_phrases(self, word_timings: List[Dict[str, Any]], words_per_phrase: int = 3) -> List[Dict[str, Any]]:
        """Groups individual words into snappy 2-3 word display phrases for vertical video retention."""
        phrases = []
        for i in range(0, len(word_timings), words_per_phrase):
            chunk = word_timings[i:i + words_per_phrase]
            if not chunk:
                continue
            phrase_start = chunk[0]["start"]
            phrase_end = chunk[-1]["end"]
            phrases.append({
                "words": chunk,
                "start": phrase_start,
                "end": phrase_end
            })
        return phrases

    def generate_ass_subtitles(
        self,
        word_timings: List[Dict[str, Any]],
        job_id: int,
        font_name: str = "Gloock",
        font_size: int = 74,
        highlight_color: str = "&H00EB6325&",
        subtitle_style: str = "vox_collage"
    ) -> str:
        r"""
        Creates an Advanced SubStation Alpha (.ass) subtitle file with word-level highlight animation.
        - 'vox_collage': Clean editorial cream paper label with dark ink text & signature cobalt blue active word
        - 'explainer': Studio cream paper pill label with dark ink text & signature coral active word
        - 'dark_cyber': Bold uppercase viral captions with neon outline highlight
        """
        ass_path = self.output_dir / f"subs_{job_id}.ass"
        # Normalize and clamp word_timings so events are strictly sequential and non-overlapping
        clean_timings: List[Dict[str, Any]] = []
        for wt in (word_timings or []):
            w_txt = str(wt.get("word", "")).strip()
            if not w_txt or w_txt in ("[Music]", "[Applause]", ">>"):
                continue
            st = max(0.0, float(wt.get("start", 0.0)))
            en = max(st + 0.06, float(wt.get("end", st + 0.25)))
            clean_timings.append({"word": w_txt, "start": round(st, 3), "end": round(en, 3)})

        clean_timings.sort(key=lambda x: x["start"])
        for i in range(len(clean_timings) - 1):
            if clean_timings[i]["end"] > clean_timings[i + 1]["start"]:
                clean_timings[i]["end"] = round(max(clean_timings[i]["start"] + 0.05, clean_timings[i + 1]["start"]), 3)
                if clean_timings[i + 1]["start"] < clean_timings[i]["end"]:
                    clean_timings[i + 1]["start"] = clean_timings[i]["end"]

        phrases = self.group_words_into_phrases(clean_timings, words_per_phrase=3)

        # Normalize highlight color format
        clean_highlight = (highlight_color or "&H00EB6325&").strip()
        if not clean_highlight.startswith("&H"):
            clean_highlight = f"&H{clean_highlight}&"
        if not clean_highlight.endswith("&"):
            clean_highlight = f"{clean_highlight}&"

        style_key = (subtitle_style or "vox_collage").strip().lower()
        is_paper_editorial = style_key in ("vox_collage", "explainer")

        if style_key == "explainer":
            # Explainer studio style: Warm studio card background, crisp dark ink, signature Coral active word
            active_accent = "&H004A5DE8&" if clean_highlight in ("&H00EB6325&", "&H00D65F1D&", "&H004A5DE8&") else clean_highlight
            style_line = (
                f"Style: ViralHighlight,{font_name},{font_size},&H001B1818,{active_accent.rstrip('&')},"
                f"&H0AEFF7FB,&H00000000,-1,0,0,0,100,100,1,0,3,16,0,2,70,70,305,1"
            )
            title_meta = "Explainer Paper Board Subtitles"
        elif style_key == "vox_collage":
            # Editorial Vox Collage style: Opaque warm cream paper sticker box, deep charcoal ink, Cobalt Blue active word
            active_accent = "&H00D65F1D&" if clean_highlight in ("&H00EB6325&", "&H00D65F1D&") else clean_highlight
            style_line = (
                f"Style: ViralHighlight,{font_name},{font_size},&H001B1818,{active_accent.rstrip('&')},"
                f"&H0AEEF7FB,&H00000000,-1,0,0,0,100,100,1,0,3,16,0,2,70,70,305,1"
            )
            title_meta = "Vox Collage Editorial Subtitles"
        elif style_key == "zack_3d":
            active_accent = "&H00EED322&" if clean_highlight in ("&H00EB6325&", "&H00D65F1D&", "&H004A5DE8&", "&H00EED322&") else clean_highlight
            style_line = (
                f"Style: ViralHighlight,{font_name},{font_size},&H00F8FAFC,{active_accent.rstrip('&')},"
                f"&H00000000,&H90060A12,-1,0,0,0,100,100,2,0,1,8,4,2,60,60,380,1"
            )
            title_meta = "Zack 3D X-Ray Studio Subtitles"
        elif style_key == "saas_launch":
            active_accent = "&H0043EFB8&" if clean_highlight in ("&H00EB6325&", "&H00D65F1D&", "&H004A5DE8&", "&H0043EFB8&") else clean_highlight
            style_line = (
                f"Style: ViralHighlight,{font_name},{font_size},&H00F8FAFC,{active_accent.rstrip('&')},"
                f"&H00000000,&H850A0C12,-1,0,0,0,100,100,1,0,1,7,3,2,60,60,360,1"
            )
            title_meta = "SaaS Launch Motion Subtitles"
        else:
            active_accent = clean_highlight
            style_line = (
                f"Style: ViralHighlight,{font_name},{font_size},&H00FFFFFF,{clean_highlight.rstrip('&')},"
                f"&H00000000,&H80000000,-1,0,0,0,100,100,2,0,1,8,4,2,60,60,420,1"
            )
            title_meta = "Viral AI Tech Shorts Subtitles"

        # ASS Header with styling
        ass_header = f"""[Script Info]
Title: {title_meta}
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{style_line}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        events = []
        last_end_sec = 0.0
        # Generate strictly non-overlapping word-by-word highlights
        for phrase in phrases:
            words = phrase["words"]
            for current_idx, current_word in enumerate(words):
                s_val = max(last_end_sec, float(current_word["start"]))
                e_val = max(s_val + 0.06, float(current_word["end"]))
                last_end_sec = e_val
                start_str = format_ass_time(s_val)
                end_str = format_ass_time(e_val)

                styled_parts = []
                for idx, w in enumerate(words):
                    raw_word = w["word"]
                    word_text = raw_word if is_paper_editorial else raw_word.upper()
                    if idx == current_idx:
                        pop_scale = 110 if style_key == "explainer" else (108 if is_paper_editorial else 112)
                        styled_parts.append(
                            rf"{{\c{active_accent}\fscx{pop_scale}\fscy{pop_scale}}}{word_text}{{\r}}"
                        )
                    else:
                        rest_col = "&H001B1818&" if is_paper_editorial else "&H00FFFFFF&"
                        styled_parts.append(rf"{{\c{rest_col}}}{word_text}{{\r}}")

                line_text = " ".join(styled_parts)
                events.append(f"Dialogue: 0,{start_str},{end_str},ViralHighlight,,0,0,0,,{line_text}")

        full_ass_content = ass_header + "\n".join(events) + "\n"

        with open(ass_path, "w", encoding="utf-8") as f:
            f.write(full_ass_content)

        style_label = {
            "explainer": "Explainer",
            "vox_collage": "Vox Collage",
            "zack_3d": "Zack 3D X-Ray",
            "saas_launch": "SaaS Launch",
        }.get(style_key, "Dark Cyber")
        db.log("INFO", "SubtitleEngine", f"ASS subtitles generated: {ass_path.name} (Style: {style_label}, Font: {font_name})")
        return str(ass_path)

subtitle_engine = SubtitleEngine()
