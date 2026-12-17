import asyncio
import glob
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional
import config
from config import AUDIO_DIR, BASE_DIR, VOICE_NAME, VOICE_RATE, VOICE_PITCH
from modules.database import db
from modules.voicestudio_client import voicestudio_client, edge_rate_to_speed, tone_to_instructions

# Expressive Man-Style Sentence & Reaction Tone Presets
# Tuned for human creator cadence: energetic hooks, conversational reactions,
# pre-reveal chest drops with deliberate pauses, and crisp stat emphasis.
SENTENCE_TONES: Dict[str, Dict[str, Any]] = {
    "hook": {
        "rate": "+14%",
        "pitch": "+2Hz",
        "pause_before_ms": 0,
        "pause_after_ms": 240,
        "sfx": "bass_impact",
        "label": "Hook (Punchy Opener + Beat)"
    },
    "reaction": {
        "rate": "+6%",
        "pitch": "+3Hz",
        "pause_before_ms": 110,
        "pause_after_ms": 220,
        "sfx": "reaction_pop",
        "label": "Reaction (Conversational Surprise)"
    },
    "reveal": {
        "rate": "+5%",
        "pitch": "-4Hz",
        "pause_before_ms": 180,
        "pause_after_ms": 210,
        "sfx": "riser_swell",
        "label": "Reveal / Pivot (Dramatic Pause + Chest Drop)"
    },
    "stat": {
        "rate": "+8%",
        "pitch": "-1Hz",
        "pause_before_ms": 70,
        "pause_after_ms": 180,
        "sfx": "chime_ding",
        "label": "Stat / Milestone (Deliberate Emphasis)"
    },
    "warning": {
        "rate": "+10%",
        "pitch": "-3Hz",
        "pause_before_ms": 80,
        "pause_after_ms": 180,
        "sfx": "whoosh_air",
        "label": "Warning / Stakes (Low Tension)"
    },
    "outro": {
        "rate": "+12%",
        "pitch": "+0Hz",
        "pause_before_ms": 120,
        "pause_after_ms": 0,
        "sfx": "whoosh_air",
        "label": "Outro (Confident Sign-Off)"
    },
    "explain": {
        "rate": "+11%",
        "pitch": "-1Hz",
        "pause_before_ms": 0,
        "pause_after_ms": 120,
        "sfx": None,
        "label": "Explanation (Natural Narrative Flow)"
    }
}

# Natural male broadcast vocal mastering chain (ffmpeg-skill VOICE_CHAIN: de-esser + chest warmth + soft -1 dBFS limiter)
MALE_VOCAL_MASTER_FILTER = (
    "highpass=f=80,"
    "deesser=i=0.4,"
    "equalizer=f=135:width_type=h:width=90:g=2.5,"
    "equalizer=f=3100:width_type=h:width=1100:g=1.4,"
    "acompressor=threshold=-18dB:ratio=3:attack=5:release=80:makeup=2,"
    "alimiter=limit=0.891251:level=disabled:latency=1"
)

SKILL_REF_DIR = BASE_DIR / ".agents" / "skills" / "audio-pausing-naturality" / "references"

DEFAULT_PACING_PROFILES: Dict[str, Dict[str, Any]] = {
    "sns-short": {
        "target_keep_silence_ms": 90,
        "max_keep_silence_ms": 180,
        "pad_before_speech_ms": 30,
        "pad_after_speech_ms": 60,
        "trim_leading_max_ms": 40,
        "trim_trailing_max_ms": 70,
        "micro_fade_ms": 3,
        "max_words_per_beat": 12,
        "duck_amount_db": 12.0,
        "duck_threshold_db": -26.0,
        "duck_attack_ms": 20.0,
        "duck_release_ms": 320.0,
    },
    "youtube-talk": {
        "target_keep_silence_ms": 220,
        "max_keep_silence_ms": 360,
        "pad_before_speech_ms": 55,
        "pad_after_speech_ms": 115,
        "trim_leading_max_ms": 50,
        "trim_trailing_max_ms": 120,
        "micro_fade_ms": 4,
        "max_words_per_beat": 14,
        "duck_amount_db": 12.0,
        "duck_threshold_db": -26.0,
        "duck_attack_ms": 20.0,
        "duck_release_ms": 380.0,
    },
    "podcast-natural": {
        "target_keep_silence_ms": 420,
        "max_keep_silence_ms": 780,
        "pad_before_speech_ms": 120,
        "pad_after_speech_ms": 200,
        "trim_leading_max_ms": 100,
        "trim_trailing_max_ms": 240,
        "micro_fade_ms": 5,
        "max_words_per_beat": 16,
        "duck_amount_db": 14.0,
        "duck_threshold_db": -28.0,
        "duck_attack_ms": 25.0,
        "duck_release_ms": 450.0,
    },
}

DEFAULT_PHONETIC_LEXICON: Dict[str, str] = {
    "CLI": "C L I",
    "API": "A P I",
    "APIs": "A P I s",
    "SDK": "S D K",
    "UI": "U I",
    "UX": "U X",
    "SQL": "S Q L",
    "JSON": "jay-sawn",
    "GSAP": "jee-sap",
    "FFmpeg": "ff-mpeg",
    "ffmpeg": "ff-mpeg",
    "ffprobe": "ff-probe",
    "OAuth": "oh-auth",
    "CVE": "C V E",
    "TOTP": "T O T P",
    "2FA": "two F A",
    "MFA": "M F A",
    "URL": "U R L",
    "URLs": "U R Ls",
    "SSH": "S S H",
    "XSS": "X S S",
    "RCE": "R C E",
    "GPU": "G P U",
    "GPUs": "G P Us",
    "CPU": "C P U",
    "LLM": "L L M",
    "MCP": "M C P",
    "TTS": "T T S",
    "AI": "A I",
    "Linux": "linnucks",
    "CUDA": "koo-dah",
    "WebAuthn": "web auth-en",
    "FIDO2": "fido two",
    "WebM": "web em",
    "LUFS": "luffs",
    "keyframes": "key-frames",
}


def load_pacing_profiles() -> Dict[str, Dict[str, Any]]:
    prof_file = SKILL_REF_DIR / "pacing-profiles.json"
    if prof_file.exists():
        try:
            data = json.loads(prof_file.read_text(encoding="utf-8"))
            if isinstance(data.get("profiles"), dict) and data["profiles"]:
                return data["profiles"]
        except Exception:
            pass
    return DEFAULT_PACING_PROFILES


def load_phonetic_lexicon() -> Dict[str, str]:
    lex_file = SKILL_REF_DIR / "phonetic-lexicon.json"
    merged = dict(DEFAULT_PHONETIC_LEXICON)
    if lex_file.exists():
        try:
            data = json.loads(lex_file.read_text(encoding="utf-8"))
            for k, v in data.items():
                if not k.startswith("_") and isinstance(v, str):
                    merged[k] = v
        except Exception:
            pass
    return merged


_HINGLISH_MARKERS = re.compile(
    r"\b(hai|hain|nahi|nahin|kyunki|lekin|magar|mein|sirf|kaise|kaisa|karo|karein|diya|gaya|raha|rahe|"
    r"suno|dekho|socho|kamaal|yeh|woh|apne|aapka|aapke|bina|seedhe|baare|peeche|duniya|waqt|dino|dinon|saal|lakho)\b",
    re.IGNORECASE,
)


def is_hinglish_text(text: str) -> bool:
    """Detects Romanized Hinglish speech cleanly without misclassifying standard English prose."""
    if not text or re.search(r"[\u0900-\u097F]", text):
        return False
    return len(_HINGLISH_MARKERS.findall(text)) >= 2


def resolve_pacing_profile(
    profile_name: Optional[str] = None,
    visual_style: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolves the active audio pacing & breath profile (`sns-short`, `youtube-talk`, `podcast-natural`)."""
    profiles = load_pacing_profiles()
    raw = (profile_name or os.getenv("AUDIO_PACING_PROFILE") or getattr(config, "AUDIO_PACING_PROFILE", "auto")).strip().lower()
    if raw in profiles:
        chosen = raw
    else:
        vs = (visual_style or "").strip().lower()
        chosen = "youtube-talk" if vs in ("vox_collage", "explainer") else "sns-short"
    out = dict(profiles.get(chosen, DEFAULT_PACING_PROFILES["sns-short"]))
    out["name"] = chosen
    return out


def resolve_voice_tone_mode(override: Optional[str] = None) -> str:
    """Returns 'uniform' (one locked voice + consistent tone inside each video) or 'expressive'."""
    raw = (override or os.getenv("VOICE_TONE_MODE") or getattr(config, "VOICE_TONE_MODE", "uniform")).strip().lower()
    return raw if raw in ("uniform", "expressive") else "uniform"


def resolve_sound_effects_mode(override: Optional[str] = None) -> str:
    """Returns 'clean' (voice only, zero SFX/bed), 'bed_only' (uniform bed, no mixed SFX), or 'cinematic'."""
    raw = (override or os.getenv("SOUND_EFFECTS_MODE") or getattr(config, "SOUND_EFFECTS_MODE", "clean")).strip().lower()
    return raw if raw in ("clean", "bed_only", "cinematic") else "clean"


def apply_spoken_phonetics(text: str) -> str:
    """
    Two-layer spoken script transformer (hyperframes script-voice.md):
    Converts ellipses -> reliable em-dash pauses, slash commands -> 'slash <name>',
    domain dots -> 'dot', and initialisms/compounds via phonetic-lexicon.json WITHOUT changing display subtitles.
    """
    if not text:
        return ""
    out = re.sub(r"\s*(?:\.\.\.|…)\s*", " — ", text)
    # Slash commands: /zack-3d -> slash zack three d, /learn -> slash learn
    out = re.sub(
        r"(?<!\w)/([A-Za-z][A-Za-z0-9_-]{1,28})\b",
        lambda m: "slash " + m.group(1).replace("-", " ").replace("_", " "),
        out,
    )
    # Web domains (e.g., stayingahead.com -> stayingahead dot com) while skipping numeric decimals
    out = re.sub(
        r"\b([A-Za-z][A-Za-z0-9-]{1,30})\.(com|org|net|ai|io|dev|edu|gov)\b",
        r"\1 dot \2",
        out,
        flags=re.IGNORECASE,
    )
    lexicon = load_phonetic_lexicon()
    # Replace longer keys first with script-aware boundaries (supports Latin, Devanagari, and Hindi-English hyphens).
    # Standalone uppercase 'AI' uses flags=0 so lowercase Hinglish words ('hai', 'bhai', 'gayi') never match.
    for term in sorted(lexicon.keys(), key=len, reverse=True):
        spoken = lexicon[term]
        if re.search(r"[\u0900-\u097F]", term):
            out = re.sub(rf"(?<![A-Za-z0-9\u0900-\u097F]){re.escape(term)}(?![A-Za-z0-9\u0900-\u097F])", spoken, out)
        else:
            flags = 0 if term.isupper() else re.IGNORECASE
            out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", spoken, out, flags=flags)
    return re.sub(r"\s+", " ", out).strip()

MALE_ENGLISH_FALLBACKS = [
    "en-US-AndrewNeural",
    "en-US-BrianMultilingualNeural",
    "en-US-ChristopherNeural",
    "en-US-GuyNeural",
    "en-GB-RyanNeural",
]

MALE_HINDI_FALLBACKS = [
    "hi-IN-MadhurNeural",
    "en-US-BrianMultilingualNeural",
    "en-IN-PrabhatNeural",
    "en-US-AndrewNeural",
]

_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen"
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SCALES = ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (10**3, "thousand"))


def int_to_english_words(n: int) -> str:
    """Converts a non-negative integer into clean spoken English words."""
    if n < 0:
        return "minus " + int_to_english_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        t, r = divmod(n, 10)
        return _TENS[t] if r == 0 else f"{_TENS[t]} {_ONES[r]}"
    if n < 1000:
        h, r = divmod(n, 100)
        return f"{_ONES[h]} hundred" if r == 0 else f"{_ONES[h]} hundred {int_to_english_words(r)}"
    for scale_val, scale_name in _SCALES:
        if n >= scale_val:
            q, r = divmod(n, scale_val)
            left = f"{int_to_english_words(q)} {scale_name}"
            return left if r == 0 else f"{left} {int_to_english_words(r)}"
    return str(n)


def year_to_english_words(year: int) -> str:
    """Pronounces 4-digit calendar years naturally in English (e.g. 1930 -> 'nineteen thirty')."""
    if year == 2000:
        return "two thousand"
    if 2001 <= year <= 2009:
        return f"two thousand {_ONES[year - 2000]}"
    if 2010 <= year <= 2099:
        hi, lo = divmod(year, 100)
        return f"{int_to_english_words(hi)} {int_to_english_words(lo)}"
    hi, lo = divmod(year, 100)
    if lo == 0:
        return f"{int_to_english_words(hi)} hundred"
    if lo < 10:
        return f"{int_to_english_words(hi)} oh {_ONES[lo]}"
    return f"{int_to_english_words(hi)} {int_to_english_words(lo)}"


def _decimal_to_english_words(num_str: str) -> str:
    clean = num_str.replace(",", "").strip()
    if "." in clean:
        int_part, frac_part = clean.split(".", 1)
        left = int_to_english_words(int(int_part)) if int_part else "zero"
        right = " ".join(_ONES[int(ch)] for ch in frac_part if ch.isdigit())
        return f"{left} point {right}" if right else left
    return int_to_english_words(int(clean))


def convert_numbers_to_english_speech(text: str) -> str:
    """
    Rewrites digits, percentages, currencies, years, alphanumeric version tags,
    and Hindi Devanagari number words into pure English spoken words so Hindi TTS
    (Instagram / Facebook Reels) pronounces every number in English.
    """
    if not text:
        return text

    # 1. Normalize Devanagari digits (०-९) -> ASCII 0-9
    deva_trans = str.maketrans("०१२३४५६७८९", "0123456789")
    out = text.translate(deva_trans)

    # 2. Compound & unambiguous Devanagari Hindi number phrases -> English words
    deva_units = {
        "शून्य": 0, "जीरो": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4,
        "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9,
        "दस": 10, "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15,
        "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19, "बीस": 20, "पच्चीस": 25,
        "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90,
    }
    out = re.sub(r"साढ़े\s+(एक|दो|तीन|चार|पांच|पाँच|छह|सात|आठ|नौ|दस)", lambda m: f"{_ONES[deva_units[m.group(1)]]} point five", out)
    out = re.sub(r"\bडेढ़\b|(?<!\S)डेढ़(?!\S)", "one point five", out)
    out = re.sub(r"(?<!\S)ढाई(?!\S)", "two point five", out)

    # Compound X सौ Y / X सौ
    unit_pat = "|".join(deva_units.keys())
    out = re.sub(
        rf"({unit_pat})\s+सौ(?:\s+({unit_pat}))?",
        lambda m: int_to_english_words(deva_units[m.group(1)] * 100 + (deva_units[m.group(2)] if m.group(2) else 0)),
        out,
    )

    # Numeric + Devanagari scale expressions (e.g. '5 करोड़' -> 'fifty million', 'दो लाख' -> 'two hundred thousand')
    def _num_val(tok: str) -> Optional[float]:
        tok_c = tok.strip().replace(",", "")
        if tok_c in deva_units:
            return float(deva_units[tok_c])
        try:
            return float(tok_c)
        except ValueError:
            return None

    scale_multipliers = {
        "लाख": 100_000,
        "करोड़": 10_000_000,
        "हज़ार": 1_000,
        "हजार": 1_000,
    }
    num_or_deva_pat = rf"(?:\d[\d,\.]*|{unit_pat})"
    out = re.sub(
        rf"(?<!\S)({num_or_deva_pat})\s+(लाख|करोड़|हज़ार|हजार)(?=(?:\s|[।,.!?]|$))",
        lambda m: int_to_english_words(int(round(_num_val(m.group(1)) * scale_multipliers[m.group(2)])))
        if _num_val(m.group(1)) is not None else m.group(0),
        out,
    )

    # Unambiguous standalone Hindi cardinals (excluding 'एक'/'दो' unless followed by a numeric unit/scale)
    unit_followers = r"(?:सौ|मिलियन|बिलियन|ट्रिलियन|गुना|प्रतिशत|सेकंड|मिनट|घंटे|दिन|दिनों|हफ्ते|साल|मंजिल|मंजिला|फ्लोर|percent|million|billion|thousand|hundred|times|x)"
    out = re.sub(
        rf"(?<!\S)(एक|दो)\s+({unit_followers})",
        lambda m: f"{_ONES[deva_units[m.group(1)]]} {m.group(2)}",
        out,
    )
    safe_standalone = [k for k in deva_units if k not in ("एक", "दो")]
    standalone_pat = "|".join(sorted(safe_standalone, key=len, reverse=True))
    out = re.sub(
        rf"(?<!\S)({standalone_pat})(?=(?:\s|[।,.!?]|$))",
        lambda m: int_to_english_words(deva_units[m.group(1)]),
        out,
    )

    # Remaining standalone Hindi scale & multiplier words -> English words
    scale_word_map = [
        (r"प्रतिशत", "percent"),
        (r"गुना", "times"),
        (r"हज़ारों|हजारों", "thousands"),
        (r"हज़ार|हजार", "thousand"),
        (r"लाखों", "hundreds of thousands"),
        (r"लाख", "hundred thousand"),
        (r"करोड़ों", "tens of millions"),
        (r"करोड़", "ten million"),
        (r"मिलियन", "million"),
        (r"बिलियन", "billion"),
        (r"ट्रिलियन", "trillion"),
    ]
    for pat, repl in scale_word_map:
        out = re.sub(rf"(?<!\S){pat}(?=(?:\s|[।,.!?]|$))", repl, out)

    # 3. Currency ($0.14, $600, ₹500)
    out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\b", lambda m: f"{_decimal_to_english_words(m.group(1))} dollars", out)
    out = re.sub(r"₹(\d[\d,]*(?:\.\d+)?)\b", lambda m: f"{_decimal_to_english_words(m.group(1))} rupees", out)

    # 4. Percentages (5%, 97.5%)
    out = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*%", lambda m: f"{_decimal_to_english_words(m.group(1))} percent", out)

    # 5. Numeric shorthands (50M, 19B, 10K, 10x)
    suffix_map = {"k": "thousand", "m": "million", "b": "billion", "t": "trillion", "x": "times"}
    out = re.sub(
        r"\b(\d[\d,]*(?:\.\d+)?)\s*([KkMmBbTtXx])\b",
        lambda m: f"{_decimal_to_english_words(m.group(1))} {suffix_map[m.group(2).lower()]}",
        out,
    )

    # 6. Mixed alphanumeric tech/AI tokens (DeepSeek-R1 -> DeepSeek R one, 2FA -> two F A, 3nm -> three nm)
    out = re.sub(
        r"\b([A-Za-z]+)-([A-Za-z]+)(\d+)\b",
        lambda m: f"{m.group(1)} {m.group(2)} {int_to_english_words(int(m.group(3)))}",
        out,
    )
    out = re.sub(
        r"\b([A-Za-z]+)-(\d+)\b",
        lambda m: f"{m.group(1)} {int_to_english_words(int(m.group(2)))}",
        out,
    )
    out = re.sub(
        r"\b([A-Za-z]+)(\d+)\b",
        lambda m: f"{m.group(1)} {int_to_english_words(int(m.group(2)))}",
        out,
    )
    out = re.sub(
        r"\b(\d+)([A-Za-z]{2,4})\b",
        lambda m: f"{int_to_english_words(int(m.group(1)))} {' '.join(m.group(2)) if m.group(2).isupper() else m.group(2)}",
        out,
    )
    out = re.sub(
        r"\b(\d+)([A-Za-z])\b",
        lambda m: f"{int_to_english_words(int(m.group(1)))} {m.group(2)}",
        out,
    )

    # 7. Standalone 4-digit calendar years (1100..2099 without commas or decimals)
    out = re.sub(
        r"(?<![\d,\.])\b(1\d{3}|20\d{2})\b(?![\d,\.])",
        lambda m: year_to_english_words(int(m.group(1))),
        out,
    )

    # 8. Remaining numbers (comma-separated integers and decimals)
    out = re.sub(
        r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b|\b\d+(?:\.\d+)?\b",
        lambda m: _decimal_to_english_words(m.group(0)),
        out,
    )
    # Clean hyphen between English number word and Devanagari word (e.g. '102-मंजिला')
    out = re.sub(r"([a-zA-Z])-(?=[\u0900-\u097F])", r"\1 ", out)

    return re.sub(r"\s+", " ", out).strip()


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    winget = glob.glob(os.path.expanduser(rf"~\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\{name}.exe"))
    candidates = winget + [
        str(BASE_DIR / "node_modules" / "ffmpeg-static" / name),
        f"/usr/bin/{name}",
        f"/usr/local/bin/{name}",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return name


class VoiceEngine:
    def __init__(self, voice: str = VOICE_NAME, rate: str = VOICE_RATE, pitch: str = VOICE_PITCH):
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.ffmpeg_bin = _find_bin("ffmpeg")
        self.ffprobe_bin = _find_bin("ffprobe")
        self.last_voice_cues: Dict[int, List[Dict[str, Any]]] = {}

    def get_voice_cues(self, job_id: int) -> List[Dict[str, Any]]:
        """Returns timed reaction/pause SFX cues captured during speech synthesis for `job_id`."""
        return list(self.last_voice_cues.get(int(job_id), []))

    def _split_expressive_beats(self, clean_text: str, max_words_per_beat: int = 14) -> List[str]:
        """
        Splits narration into expressive one-breath beats (<= `max_words_per_beat` words) across
        English, Devanagari Hindi, and Romanized Hinglish: sentences, em-dashes, colons,
        conversational reaction openers, and natural comma/conjunction clauses.
        """
        raw_parts = re.split(r"(?<=[.!?।])\s+|(?<=।)(?=\S)|\s*(?:—|–|\.\.\.)\s*|(?<=:)\s+", clean_text)
        beats: List[str] = []
        lead_react_re = re.compile(
            r"^(wait|seriously|crazy|insane|guess what|turns out|instead|actually|meanwhile|listen|look|think about it|believe it|"
            r"suno|dekho|socho|socho zara|yakeen mano|sach bataun|lekin|magar|bhai|dosto|"
            r"सुनो|देखो|सोचो|सोचो ज़रा|जरा सोचो|यकीन मानो|सच बताऊं|लेकिन|मगर|दरअसल)\s*,\s+(.+)$",
            re.IGNORECASE
        )
        pivot_starters = (
            "which", "while", "because", "without", "instead", "before",
            "jisne", "jisse", "jisme", "jiske", "kyunki", "lekin", "magar", "jabki", "taaki", "phir bhi", "isse pehle", "bina kisi",
            "जिसने", "जिससे", "जिसमें", "जिसके", "क्योंकि", "लेकिन", "मगर", "जबकि", "ताकि", "फिर भी", "इससे पहले", "बिना किसी",
        )

        def _append_breath_chunks(segment: str) -> None:
            words = segment.split()
            if len(words) <= max_words_per_beat:
                beats.append(segment)
                return
            # Subdivide long multi-clause breaths across English, Hinglish, and Devanagari clause pivots
            clauses = re.split(
                r"(?:(?<!\d),\s+|,\s+(?!\d)|(?<=करके)\s+|(?<=karke)\s+"
                r"|\s+(?=(?:which|while|because|without|instead|before|jisne|jisse|jisme|jiske|kyunki|lekin|magar|jabki|taaki|phir\s+bhi|isse\s+pehle|bina\s+kisi)\b)"
                r"|\s+(?=(?:जिसने|जिससे|जिसमें|जिसके|क्योंकि|लेकिन|मगर|जबकि|ताकि|फिर\s+भी|इससे\s+पहले|बिना\s+किसी)(?:\s|$)))",
                segment,
                flags=re.IGNORECASE,
            )
            # If an unbroken run-on clause is still longer than a single breath, split gently near natural connectors
            refined_clauses: List[str] = []
            for cl in clauses:
                cl_s = cl.strip()
                if not cl_s:
                    continue
                cw = cl_s.split()
                if len(cw) > max_words_per_beat:
                    mid = len(cw) // 2
                    split_at = mid
                    for offset in range(0, min(5, mid - 2)):
                        for cand in (mid - offset, mid + offset):
                            if 3 <= cand <= len(cw) - 3 and cw[cand].lower() in ("aur", "ya", "par", "toh", "ki", "ke", "और", "या", "पर", "तो"):
                                split_at = cand
                                break
                        else:
                            continue
                        break
                    refined_clauses.append(" ".join(cw[:split_at]))
                    refined_clauses.append(" ".join(cw[split_at:]))
                else:
                    refined_clauses.append(cl_s)

            buf = ""
            for cl in refined_clauses:
                cl_l = cl.lower()
                starts_with_pivot = any(cl_l.startswith(p + " ") or cl_l == p for p in pivot_starters)
                candidate = f"{buf} {cl}" if (buf and starts_with_pivot) else (f"{buf}, {cl}" if buf else cl)
                if len(candidate.split()) <= max_words_per_beat or len(buf.split()) < 4:
                    buf = candidate
                else:
                    beats.append(buf.strip())
                    buf = cl
            if buf.strip():
                beats.append(buf.strip())

        for part in raw_parts:
            seg = part.strip()
            if len(seg) < 2:
                continue
            m = lead_react_re.match(seg)
            if m and len(m.group(2).split()) >= 3:
                beats.append(m.group(1).strip() + ".")
                _append_breath_chunks(m.group(2).strip())
            else:
                _append_breath_chunks(seg)

        return [b for b in beats if len(b.strip()) > 1]

    def _detect_sentence_tone(self, sentence: str, idx: int, total_sentences: int) -> Dict[str, Any]:
        """Classifies each beat across English, Hindi & Hinglish into its male reaction, reveal, stat, warning, or explain cadence."""
        text_lower = sentence.lower().strip()

        if idx == 0:
            return SENTENCE_TONES["hook"]

        if idx == total_sentences - 1 or any(k in text_lower for k in ["follow the spy", "subscribe", "the spy ko follow", "the spy को फॉलो", "surakshit", "safe rahein", "safe rehne"]):
            return SENTENCE_TONES["outro"]

        # Short conversational reaction beats (Unicode-safe boundaries so Devanagari matras like सुनो/देखो/सोचो match cleanly)
        reaction_keywords = [
            "wait", "seriously", "crazy", "insane", "wild part", "guess what", "think about",
            "no way", "unbelievable", "shocking", "believe it",
            "suno", "dekho", "socho", "kamaal", "hairan", "bhai", "sach bataun", "yakeen mano",
            "सुनो", "देखो", "सोचो", "कमाल", "हैरान", "यकीन", "अरे", "सच बताऊं"
        ]
        if (
            any(re.search(rf"(?<![a-z0-9\u0900-\u097F]){re.escape(k)}(?![a-z0-9\u0900-\u097F])", text_lower) for k in reaction_keywords)
            or (sentence.endswith("?") and len(sentence.split()) <= 10)
        ):
            return SENTENCE_TONES["reaction"]

        # Dramatic reveal / plot-twist pivots
        reveal_keywords = [
            "here is how", "here's how", "here is why", "here's why", "the secret", "turns out",
            "instead", "until", "plot twist", "reality is", "truth is",
            "lekin", "magar", "par sach", "asli raaz", "twist yeh", "darasal",
            "लेकिन", "मगर", "असली राज़", "दरअसल", "सच यह", "हकीकत में"
        ]
        if any(k in text_lower for k in reveal_keywords):
            return SENTENCE_TONES["reveal"]

        # Warning / high-stakes danger cues
        warning_keywords = [
            "khatarnak", "khatre", "danger", "warning", "leak", "hack", "compromise",
            "nuksan", "attackers", "malware", "ransomware", "bypass", "exploit", "exposed",
            "खतरनाक", "खतरे", "लीक", "हैक", "नुकसान", "अटैक", "हमलावर"
        ]
        if any(k in text_lower for k in warning_keywords):
            return SENTENCE_TONES["warning"]

        # Big stats / milestone emphasis (includes converted English number words for Hindi/Hinglish TTS beats)
        stat_markers = [
            "million", "billion", "trillion", "thousand", "hundred", "crore", "lakh", "percent", "%",
            "stories", "floors", "days", "dino", "dinon", "saal", "guna",
            "फ्लोर", "मंजिल", "मंजिला", "दिन", "दिनों", "साल", "करोड़", "लाख", "गुना", "प्रतिशत"
        ]
        if re.search(r"\b\d[\d,\.]*\b", text_lower) or any(
            re.search(rf"(?<![a-z0-9\u0900-\u097F]){re.escape(k)}(?![a-z0-9\u0900-\u097F])", text_lower)
            if k != "%" else "%" in text_lower
            for k in stat_markers
        ):
            return SENTENCE_TONES["stat"]

        return SENTENCE_TONES["explain"]

    def _trim_trailing_silence(
        self,
        seg_file: Path,
        pad_after_ms: int = 60,
        pad_before_ms: int = 25,
        src_file: Optional[Path] = None,
    ) -> None:
        """
        Speech-aware breath trim (from ffmpeg-skill silence.py/pacing.py):
        Preserves natural asymmetric trailing vocal resonance (`pad_after_ms`) and slight onset headroom (`pad_before_ms`)
        instead of harshly clipping syllables or leaving robotic dead air.
        """
        input_file = src_file or seg_file
        trimmed = seg_file.with_suffix(".trim.mp3")
        stop_tail = max(0.025, min(0.18, pad_after_ms / 1000.0))
        lead_head = max(0.015, min(0.08, pad_before_ms / 1000.0))
        af = (
            f"silenceremove=start_periods=1:start_silence={lead_head:.3f}:start_threshold=-46dB,"
            f"areverse,silenceremove=start_periods=1:start_silence={stop_tail:.3f}:start_threshold=-46dB,areverse"
        )
        cmd = [
            self.ffmpeg_bin, "-y",
            "-i", str(input_file),
            "-af", af,
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(trimmed)
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True)
            if trimmed.exists() and trimmed.stat().st_size > 256:
                trimmed.replace(seg_file)
        except Exception:
            if trimmed.exists():
                trimmed.unlink(missing_ok=True)
            if src_file and src_file.exists() and not seg_file.exists():
                shutil.copyfile(src_file, seg_file)

    def _get_audio_file_duration(self, file_path: Path) -> float:
        """Measures exact audio duration in seconds via ffprobe."""
        try:
            probe = subprocess.run(
                [self.ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(file_path)],
                capture_output=True, text=True, check=True
            )
            return float(probe.stdout.strip())
        except Exception:
            size = os.path.getsize(file_path)
            return max(0.5, size / 6000.0)

    def _stitch_segments_with_pauses(
        self,
        segments_with_pauses: List[Tuple[Path, int, int]],
        output_path: Path,
        micro_fade_ms: int = 3
    ) -> None:
        """
        Stitches vocal segments with exact before/after pacing pauses, 3-5ms micro-fades
        to prevent splice clicks (pacing.py micro_fade_ms), and natural broadcast vocal chain.
        """
        fade_sec = max(0.002, micro_fade_ms / 1000.0)
        inputs: List[str] = []
        filter_parts: List[str] = []
        for idx, (seg_file, pause_before_ms, pause_after_ms) in enumerate(segments_with_pauses):
            inputs.extend(["-i", str(seg_file)])
            chain = [
                f"afade=t=in:d={fade_sec:.3f}",
                f"areverse,afade=t=in:d={fade_sec:.3f},areverse",
            ]
            if pause_before_ms > 0:
                chain.append(f"adelay={pause_before_ms}|{pause_before_ms}")
            if pause_after_ms > 0:
                chain.append(f"apad=pad_dur={pause_after_ms / 1000.0}")
            filter_parts.append(f"[{idx}:a]{','.join(chain)}[a{idx}];")

        concat_inputs = "".join([f"[a{k}]" for k in range(len(segments_with_pauses))])
        filter_complex = (
            "".join(filter_parts)
            + f"{concat_inputs}concat=n={len(segments_with_pauses)}:v=0:a=1[stitched];"
            + f"[stitched]{MALE_VOCAL_MASTER_FILTER}[outa]"
        )

        cmd = [
            self.ffmpeg_bin, "-y",
            *inputs,
            "-filter_complex", filter_complex,
            "-map", "[outa]",
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(output_path)
        ]
        subprocess.run(cmd, check=True, capture_output=True)

    def _apply_male_mastering(self, raw_path: Path, output_path: Path) -> None:
        """Applies broadcast male vocal mastering to a single-pass audio file."""
        cmd = [
            self.ffmpeg_bin, "-y",
            "-i", str(raw_path),
            "-af", MALE_VOCAL_MASTER_FILTER,
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(output_path)
        ]
        subprocess.run(cmd, check=True, capture_output=True)

    def _build_male_candidate_list(self, preferred_voice: str, is_hindi: bool) -> List[str]:
        """Builds a strictly male voice list prioritizing language compatibility."""
        base_pool = MALE_HINDI_FALLBACKS if is_hindi else MALE_ENGLISH_FALLBACKS
        ordered = []
        for v in [preferred_voice] + base_pool:
            if v and v not in ordered:
                ordered.append(v)
        return ordered

    async def _stream_edge_tts_once(
        self,
        text: str,
        out_path: Path,
        voice: str,
        rate: str,
        pitch: str,
        time_offset: float = 0.0
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        import edge_tts

        comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
        seg_words: List[Dict[str, Any]] = []
        seg_sentences: List[Dict[str, Any]] = []
        audio_bytes = bytearray()

        async for chunk in comm.stream():
            chunk_type = chunk.get("type")
            if chunk_type == "audio":
                audio_bytes.extend(chunk["data"])
            elif chunk_type == "WordBoundary":
                offset_sec = chunk["offset"] / 10_000_000.0
                duration_sec = chunk["duration"] / 10_000_000.0
                seg_words.append({
                    "word": chunk["text"],
                    "start": round(time_offset + offset_sec, 3),
                    "end": round(time_offset + offset_sec + duration_sec, 3)
                })
            elif chunk_type == "SentenceBoundary":
                offset_sec = chunk["offset"] / 10_000_000.0
                duration_sec = chunk["duration"] / 10_000_000.0
                seg_sentences.append({
                    "start": offset_sec,
                    "end": offset_sec + duration_sec,
                    "sentence": chunk["text"]
                })

        if len(audio_bytes) < 256:
            raise RuntimeError(f"Empty audio returned for {voice} ({rate}, {pitch})")

        with open(out_path, "wb") as f:
            f.write(bytes(audio_bytes))

        return seg_words, seg_sentences

    async def _synthesize_segment_male_resilient(
        self,
        text: str,
        out_path: Path,
        candidate_voices: List[str],
        rate: str,
        pitch: str,
        time_offset: float
    ) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Synthesizes one beat cleanly across strictly-male voices.
        Tries preferred voice with target rate/pitch -> same voice with +0Hz -> reliable male fallback.
        """
        last_err: Optional[Exception] = None
        for v in candidate_voices:
            param_combos = [(rate, pitch)]
            if pitch != "+0Hz":
                param_combos.append((rate, "+0Hz"))
            if v == "en-IN-PrabhatNeural":
                param_combos = [("+0%", "+0Hz")]

            for r_try, p_try in param_combos:
                for attempt in range(2):
                    try:
                        words, sents = await self._stream_edge_tts_once(
                            text, out_path, v, r_try, p_try, time_offset=time_offset
                        )
                        return v, words, sents
                    except Exception as e:
                        last_err = e
                        await asyncio.sleep(0.2 * (attempt + 1))

        raise RuntimeError(f"All male TTS candidates failed for segment: {last_err}")

    async def _synthesize_tonal_async(
        self,
        clean_text: str,
        output_path: Path,
        voice: str,
        job_id: int,
        pacing_profile: Optional[str] = None,
        visual_style: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        tone_mode: Optional[str] = None,
        sound_mode: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Synthesizes beat-by-beat male voiceover with consistent locked speaker identity,
        uniform or tonal delivery, breath trims/micro-fades, and optional SFX markers.
        """
        prof = resolve_pacing_profile(pacing_profile, visual_style)
        active_tone_mode = resolve_voice_tone_mode(tone_mode)
        active_sound_mode = resolve_sound_effects_mode(sound_mode)
        is_uniform = active_tone_mode == "uniform"
        base_rate = rate or self.rate
        base_pitch = pitch or self.pitch
        max_words = int(prof.get("max_words_per_beat", 14))
        target_keep_ms = int(prof.get("target_keep_silence_ms", 120))
        max_keep_ms = int(prof.get("max_keep_silence_ms", 240))
        pad_before_ms = int(prof.get("pad_before_speech_ms", 30))
        pad_after_ms = int(prof.get("pad_after_speech_ms", 60))
        micro_fade_ms = int(prof.get("micro_fade_ms", 3))

        is_hindi = bool(re.search(r"[\u0900-\u097F]", clean_text)) or is_hinglish_text(clean_text) or "hi-" in voice.lower()
        beats = self._split_expressive_beats(clean_text, max_words_per_beat=max_words)

        if len(beats) < 2:
            return await self._synthesize_async(clean_text, output_path, voice, base_rate, base_pitch)

        temp_dir = AUDIO_DIR / f"tones_{job_id}_{int(time.time())}"
        temp_dir.mkdir(parents=True, exist_ok=True)

        audio_segments: List[Tuple[Path, int, int]] = []
        combined_words: List[Dict[str, Any]] = []
        voice_cues: List[Dict[str, Any]] = []
        current_time_offset = 0.0
        locked_voice: Optional[str] = None
        locked_rate: Optional[str] = None
        locked_pitch: Optional[str] = None

        try:
            prev_pause_after_ms = 0
            climax_assigned = False
            for i, sent in enumerate(beats):
                tone = self._detect_sentence_tone(sent, i, len(beats))
                is_reveal_beat = (not is_uniform) and (
                    (tone is SENTENCE_TONES["reveal"]) or (not climax_assigned and i == len(beats) // 2 and len(beats) >= 4)
                )
                if is_reveal_beat:
                    climax_assigned = True
                is_clause_continuation = (i < len(beats) - 1) and not sent.rstrip("\"'”’ )").endswith((".", "!", "?", "।"))
                seg_file = temp_dir / f"seg_{i}.mp3"

                if is_uniform:
                    pause_before_ms = 0
                    pause_after_ms = min(target_keep_ms, 85) if is_clause_continuation else target_keep_ms
                    beat_rate = locked_rate or base_rate
                    beat_pitch = locked_pitch or base_pitch
                else:
                    raw_before = int(tone.get("pause_before_ms", 0))
                    if is_reveal_beat:
                        # True ~320ms hard-silence drop immediately preceding the climax reveal hit
                        pause_before_ms = max(290, min(360, raw_before or 320))
                    elif i == 0:
                        pause_before_ms = 0
                    else:
                        # Cap pause stacking to the active pacing profile's max_keep_silence_ms
                        budget_before = max(0, max_keep_ms - prev_pause_after_ms)
                        pause_before_ms = max(0, min(raw_before, budget_before))

                    raw_after = int(tone.get("pause_after_ms", target_keep_ms))
                    if is_clause_continuation and not is_reveal_beat and tone is SENTENCE_TONES["explain"]:
                        # Gentle intra-sentence clause breath (< full-stop pause)
                        pause_after_ms = min(target_keep_ms, 95)
                    else:
                        blended_after = int(round(0.5 * raw_after + 0.5 * target_keep_ms))
                        min_floor = max(55, int(target_keep_ms * 0.7))
                        pause_after_ms = max(min_floor, min(max_keep_ms, blended_after))
                    beat_rate = tone["rate"]
                    beat_pitch = tone["pitch"]

                speech_start = current_time_offset + (pause_before_ms / 1000.0)

                candidates = (
                    [locked_voice]
                    if locked_voice and is_uniform
                    else (
                        [locked_voice] + [c for c in self._build_male_candidate_list(voice, is_hindi) if c != locked_voice]
                        if locked_voice
                        else self._build_male_candidate_list(voice, is_hindi)
                    )
                )

                used_voice, seg_words, _ = await self._synthesize_segment_male_resilient(
                    sent, seg_file, candidates, beat_rate, beat_pitch, time_offset=speech_start
                )
                self._trim_trailing_silence(seg_file, pad_after_ms=pad_after_ms, pad_before_ms=pad_before_ms)
                # Lock the first working male speaker for consistent voice identity across all beats
                if locked_voice is None:
                    locked_voice = used_voice
                    if used_voice == "en-IN-PrabhatNeural":
                        locked_rate, locked_pitch = "+0%", "+0Hz"
                    else:
                        locked_rate, locked_pitch = beat_rate, beat_pitch
                    if used_voice != voice:
                        db.log("INFO", "VoiceEngine", f"Job #{job_id} locked consistent male voice: {used_voice} (fallback from {voice})")

                duration = self._get_audio_file_duration(seg_file)

                if not seg_words:
                    words = sent.split()
                    if words:
                        total_chars = sum(max(1, len(w)) for w in words)
                        c_time = speech_start
                        for w in words:
                            w_len = max(1, len(w))
                            w_dur = duration * (w_len / total_chars)
                            seg_words.append({
                                "word": w,
                                "start": round(c_time, 3),
                                "end": round(c_time + w_dur, 3)
                            })
                            c_time += w_dur

                combined_words.extend(seg_words)
                audio_segments.append((seg_file, pause_before_ms, pause_after_ms))

                if active_sound_mode == "cinematic":
                    if is_reveal_beat:
                        hard_s = round(max(0.0, speech_start - (pause_before_ms / 1000.0)), 3)
                        hard_e = round(max(hard_s + 0.05, speech_start - 0.02), 3)
                        voice_cues.append({
                            "cue": "hard_silence",
                            "time": hard_s,
                            "end": hard_e,
                            "beat_label": "Hard Silence (Pre-Climax Drop)",
                        })
                        voice_cues.append({
                            "cue": "bass_impact",
                            "time": round(speech_start, 3),
                            "beat_label": tone["label"],
                        })
                    else:
                        sfx_type = tone.get("sfx")
                        if sfx_type:
                            if sfx_type == "riser_swell" and pause_before_ms >= 180:
                                cue_time = max(0.0, speech_start - 0.30)
                            elif sfx_type == "whoosh_air":
                                cue_time = max(0.0, speech_start - 0.14)
                            else:
                                cue_time = round(speech_start, 3)
                            voice_cues.append({
                                "cue": sfx_type,
                                "time": round(cue_time, 3),
                                "beat_label": tone["label"],
                            })

                current_time_offset = speech_start + duration + (pause_after_ms / 1000.0)
                prev_pause_after_ms = pause_after_ms

            self._stitch_segments_with_pauses(audio_segments, output_path, micro_fade_ms=micro_fade_ms)
            self.last_voice_cues[int(job_id)] = voice_cues
            return combined_words

        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)

    async def _synthesize_async(
        self,
        text: str,
        output_path: Path,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        v = voice or self.voice
        r = rate or self.rate
        p = pitch or self.pitch
        is_hindi = bool(re.search(r"[\u0900-\u097F]", text)) or "hi-" in v.lower()
        candidates = self._build_male_candidate_list(v, is_hindi)

        raw_temp = output_path.with_suffix(".raw.mp3")
        try:
            _, raw_word_boundaries, sentence_boundaries = await self._synthesize_segment_male_resilient(
                text, raw_temp, candidates, r, p, time_offset=0.0
            )
            try:
                self._apply_male_mastering(raw_temp, output_path)
            except Exception:
                shutil.copyfile(raw_temp, output_path)
        finally:
            if raw_temp.exists():
                raw_temp.unlink(missing_ok=True)

        if raw_word_boundaries:
            return raw_word_boundaries

        computed_word_timings = []
        for sb in sentence_boundaries:
            words = sb["sentence"].split()
            if not words:
                continue

            total_chars = sum(max(1, len(w)) for w in words)
            sent_start = sb["start"]
            sent_duration = max(0.2, sb["end"] - sb["start"])

            current_time = sent_start
            for w in words:
                w_len = max(1, len(w))
                w_duration = sent_duration * (w_len / total_chars)
                computed_word_timings.append({
                    "word": w,
                    "start": round(current_time, 3),
                    "end": round(current_time + w_duration, 3)
                })
                current_time += w_duration

        return computed_word_timings

    def _restore_display_timings(
        self,
        display_text: str,
        spoken_text: str,
        word_timings: List[Dict[str, Any]],
        output_file: Path,
    ) -> List[Dict[str, Any]]:
        """Maps two-layer spoken word timings back onto clean visual display tokens without leaking respellings."""
        if not word_timings or spoken_text == display_text:
            return word_timings
        try:
            from modules.subtitles import subtitle_engine
            dur = float(word_timings[-1].get("end", 0.0)) or self._get_audio_file_duration(output_file)
            return subtitle_engine.align_text_to_word_timings(display_text, word_timings, dur)
        except Exception:
            return word_timings

    def _synthesize_voicestudio(
        self,
        spoken_text: str,
        output_path: Path,
        job_id: int,
        is_hindi: bool = False,
        pacing_profile: Optional[str] = None,
        visual_style: Optional[str] = None,
        vs_voice: Optional[str] = None,
        vs_model: Optional[str] = None,
        voice_rate: Optional[str] = None,
        tone_mode: Optional[str] = None,
        sound_mode: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Synthesizes beat-by-beat speech using VoiceStudio (`POST /v1/audio/speech`)
        with auto-locked profile voice + consistent speed/tone in 'uniform' mode.
        """
        prof = resolve_pacing_profile(pacing_profile, visual_style)
        active_tone_mode = resolve_voice_tone_mode(tone_mode)
        active_sound_mode = resolve_sound_effects_mode(sound_mode)
        is_uniform = active_tone_mode == "uniform"
        base_rate = voice_rate or self.rate
        uniform_speed = edge_rate_to_speed(base_rate)

        max_words = int(prof.get("max_words_per_beat", 14))
        target_keep_ms = int(prof.get("target_keep_silence_ms", 120))
        max_keep_ms = int(prof.get("max_keep_silence_ms", 240))
        pad_before_ms = int(prof.get("pad_before_speech_ms", 30))
        pad_after_ms = int(prof.get("pad_after_speech_ms", 60))
        micro_fade_ms = int(prof.get("micro_fade_ms", 3))

        active_vs_model = (vs_model or voicestudio_client.model).strip()
        active_vs_l = active_vs_model.lower()
        is_omnivoice = active_vs_l.startswith("omnivoice")
        supports_design = is_omnivoice or active_vs_l == "voxcpm2"
        lang_code = "hi" if is_hindi else "en"
        beats = self._split_expressive_beats(spoken_text, max_words_per_beat=max_words)

        raw_target_voice = vs_voice or (voicestudio_client.hindi_voice if is_hindi else voicestudio_client.voice)
        if supports_design:
            target_voice = voicestudio_client.ensure_designed_indian_profile(raw_target_voice, lock_voice=True)
        elif active_vs_l == "kittentts":
            # KittenTTS only supports fixed English preset voices (supports_voice_design=False)
            target_voice = raw_target_voice if str(raw_target_voice).startswith("expr-voice-") else "expr-voice-4-m"
        else:
            target_voice = raw_target_voice or "default"

        openai_aliases = {
            "default", "alloy", "ash", "ballad", "cedar", "coral", "echo",
            "fable", "marin", "nova", "onyx", "sage", "shimmer", "verse",
        }
        prof_meta = voicestudio_client.get_profile_info(target_voice)
        # Only skip `seed` when VoiceStudio actually holds a reference WAV (is_locked / ref_audio_path / clone);
        # unlocked design profiles MUST receive a fixed seed so every sentence uses the same voice identity.
        has_ref_voice = (
            target_voice.strip().lower() not in openai_aliases
            and bool(prof_meta.get("has_ref") or prof_meta.get("is_locked") or str(prof_meta.get("kind") or "").lower() == "clone")
        )
        locked_seed = None if has_ref_voice else int(prof_meta.get("seed") or 42)
        design_instruct = "male, young adult, low pitch" if is_hindi else "male, young adult, low pitch, indian accent"

        def _beat_instructions(tone_meta: Dict[str, Any]) -> Optional[str]:
            if has_ref_voice:
                # Locked / cloned profiles carry ref_audio timbre consistently without shifting design tags
                return None
            if is_omnivoice:
                return design_instruct
            if not supports_design:
                return None
            return design_instruct if is_uniform else tone_to_instructions(tone_meta, is_hindi=is_hindi)

        temp_dir = AUDIO_DIR / f"vs_tones_{job_id}_{int(time.time())}"
        temp_dir.mkdir(parents=True, exist_ok=True)

        try:
            if len(beats) < 2:
                raw_wav = temp_dir / "single.wav"
                voicestudio_client.synthesize_speech(
                    text=spoken_text,
                    output_path=raw_wav,
                    voice=target_voice,
                    model=active_vs_model,
                    language=lang_code,
                    speed=uniform_speed,
                    instructions=_beat_instructions(SENTENCE_TONES["explain"]),
                    seed=locked_seed,
                    response_format="wav",
                )
                self._apply_male_mastering(raw_wav, output_path)
                duration = self._get_audio_file_duration(output_path)
                words = spoken_text.split()
                total_chars = sum(max(1, len(w)) for w in words) or 1
                timings: List[Dict[str, Any]] = []
                cur = 0.0
                for w in words:
                    wd = duration * (max(1, len(w)) / total_chars)
                    timings.append({"word": w, "start": round(cur, 3), "end": round(cur + wd, 3)})
                    cur += wd
                return timings

            audio_segments: List[Tuple[Path, int, int]] = []
            combined_words: List[Dict[str, Any]] = []
            voice_cues: List[Dict[str, Any]] = []
            current_time_offset = 0.0
            prev_pause_after_ms = 0
            climax_assigned = False

            for i, sent in enumerate(beats):
                tone = self._detect_sentence_tone(sent, i, len(beats))
                is_reveal_beat = (not is_uniform) and (
                    (tone is SENTENCE_TONES["reveal"]) or (not climax_assigned and i == len(beats) // 2 and len(beats) >= 4)
                )
                if is_reveal_beat:
                    climax_assigned = True
                is_clause_continuation = (i < len(beats) - 1) and not sent.rstrip("\"'”’ )").endswith((".", "!", "?", "।"))

                if is_uniform:
                    pause_before_ms = 0
                    pause_after_ms = min(target_keep_ms, 85) if is_clause_continuation else target_keep_ms
                    beat_speed = uniform_speed
                else:
                    raw_before = int(tone.get("pause_before_ms", 0))
                    if is_reveal_beat:
                        pause_before_ms = max(290, min(360, raw_before or 320))
                    elif i == 0:
                        pause_before_ms = 0
                    else:
                        budget_before = max(0, max_keep_ms - prev_pause_after_ms)
                        pause_before_ms = max(0, min(raw_before, budget_before))

                    raw_after = int(tone.get("pause_after_ms", target_keep_ms))
                    if is_clause_continuation and not is_reveal_beat and tone is SENTENCE_TONES["explain"]:
                        pause_after_ms = min(target_keep_ms, 95)
                    else:
                        blended_after = int(round(0.5 * raw_after + 0.5 * target_keep_ms))
                        min_floor = max(55, int(target_keep_ms * 0.7))
                        pause_after_ms = max(min_floor, min(max_keep_ms, blended_after))
                    beat_speed = edge_rate_to_speed(tone.get("rate"))

                speech_start = current_time_offset + (pause_before_ms / 1000.0)
                raw_wav = temp_dir / f"seg_{i}.wav"
                seg_mp3 = temp_dir / f"seg_{i}.mp3"

                voicestudio_client.synthesize_speech(
                    text=sent,
                    output_path=raw_wav,
                    voice=target_voice,
                    model=active_vs_model,
                    language=lang_code,
                    speed=beat_speed,
                    instructions=_beat_instructions(tone),
                    seed=locked_seed,
                    response_format="wav",
                )
                self._trim_trailing_silence(seg_mp3, pad_after_ms=pad_after_ms, pad_before_ms=pad_before_ms, src_file=raw_wav)
                duration = self._get_audio_file_duration(seg_mp3)

                words = sent.split()
                if words:
                    total_chars = sum(max(1, len(w)) for w in words)
                    c_time = speech_start
                    for w in words:
                        w_len = max(1, len(w))
                        w_dur = duration * (w_len / total_chars)
                        combined_words.append({
                            "word": w,
                            "start": round(c_time, 3),
                            "end": round(c_time + w_dur, 3),
                        })
                        c_time += w_dur

                audio_segments.append((seg_mp3, pause_before_ms, pause_after_ms))

                if active_sound_mode == "cinematic":
                    if is_reveal_beat:
                        hard_s = round(max(0.0, speech_start - (pause_before_ms / 1000.0)), 3)
                        hard_e = round(max(hard_s + 0.05, speech_start - 0.02), 3)
                        voice_cues.append({
                            "cue": "hard_silence",
                            "time": hard_s,
                            "end": hard_e,
                            "beat_label": "Hard Silence (Pre-Climax Drop)",
                        })
                        voice_cues.append({
                            "cue": "bass_impact",
                            "time": round(speech_start, 3),
                            "beat_label": tone["label"],
                        })
                    else:
                        sfx_type = tone.get("sfx")
                        if sfx_type:
                            if sfx_type == "riser_swell" and pause_before_ms >= 180:
                                cue_time = max(0.0, speech_start - 0.30)
                            elif sfx_type == "whoosh_air":
                                cue_time = max(0.0, speech_start - 0.14)
                            else:
                                cue_time = round(speech_start, 3)
                            voice_cues.append({
                                "cue": sfx_type,
                                "time": round(cue_time, 3),
                                "beat_label": tone["label"],
                            })

                current_time_offset = speech_start + duration + (pause_after_ms / 1000.0)
                prev_pause_after_ms = pause_after_ms

            self._stitch_segments_with_pauses(audio_segments, output_path, micro_fade_ms=micro_fade_ms)
            self.last_voice_cues[int(job_id)] = voice_cues
            return combined_words
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)

    def generate_speech(
        self,
        text: str,
        job_id: int,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        pacing_profile: Optional[str] = None,
        visual_style: Optional[str] = None,
        provider: Optional[str] = None,
        tone_mode: Optional[str] = None,
        sound_mode: Optional[str] = None,
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """
        Synthesizes expressive male narration with reaction beats, dramatic pauses,
        two-layer spoken phonetics (display vs spoken), pacing profiles, studio mastering,
        optional local VoiceStudio integration (`VOICE_PROVIDER=auto|voicestudio|edgetts`),
        and strictly-male EdgeTTS failover.
        Returns: (audio_file_path, word_timings)
        """
        chosen_voice = voice or self.voice
        chosen_rate = rate or self.rate
        chosen_pitch = pitch or self.pitch
        prof = resolve_pacing_profile(pacing_profile, visual_style)

        clean_text = re.sub(r"[\*\_#`]", "", text or "").strip()
        clean_text = re.sub(r"\s+", " ", clean_text)
        if not clean_text or len(clean_text) < 3:
            clean_text = "Breaking intelligence and visual story update."

        orig_display_text = clean_text
        has_devanagari = bool(re.search(r"[\u0900-\u097F]", clean_text))
        is_hindi = has_devanagari or is_hinglish_text(clean_text) or "hi-" in chosen_voice.lower()
        spoken_text = clean_text
        if is_hindi:
            # Guarantee ALL numbers, percentages, years, and scales in Hindi/Hinglish/Insta/FB audio are spoken in English
            spoken_text = convert_numbers_to_english_speech(spoken_text)
        spoken_text = apply_spoken_phonetics(spoken_text)
        male_candidates = self._build_male_candidate_list(chosen_voice, is_hindi)

        output_file = AUDIO_DIR / f"speech_{job_id}.mp3"
        self.last_voice_cues[int(job_id)] = []
        last_exception = None

        # 0. Try local/remote VoiceStudio server first when VOICE_PROVIDER is 'voicestudio' or 'auto'
        active_provider = (provider or os.getenv("VOICE_PROVIDER") or getattr(config, "VOICE_PROVIDER", "auto")).strip().lower()
        if active_provider in ("auto", "voicestudio"):
            vs_status = voicestudio_client.probe_status(timeout=1.5)
            if vs_status.get("status") == "starting":
                wait_deadline = time.time() + 30.0
                while time.time() < wait_deadline and vs_status.get("status") == "starting":
                    time.sleep(1.5)
                    vs_status = voicestudio_client.probe_status(timeout=1.5, force_refresh=True)
                    if vs_status.get("ready_to_speak"):
                        break
            if vs_status.get("ready_to_speak"):
                try:
                    vs_voice_arg = chosen_voice if (voice and not any(v in voice for v in ("Neural", "Multilingual"))) else None
                    avail_ids = {
                        str(e.get("id") or "").lower()
                        for e in (vs_status.get("engines") or [])
                        if isinstance(e, dict) and e.get("available")
                    }
                    cfg_model = voicestudio_client.model.strip()
                    vs_model_arg = cfg_model if (not avail_ids or cfg_model.lower() in avail_ids) else (vs_status.get("engine") or cfg_model)
                    db.log(
                        "INFO",
                        "VoiceEngine",
                        f"Synthesizing via VoiceStudio ({vs_model_arg} on {vs_status.get('device') or 'local'}, profile={prof['name']}) for job #{job_id}...",
                    )
                    word_timings = self._synthesize_voicestudio(
                        spoken_text,
                        output_file,
                        job_id=job_id,
                        is_hindi=is_hindi,
                        pacing_profile=prof["name"],
                        visual_style=visual_style,
                        vs_voice=vs_voice_arg,
                        vs_model=vs_model_arg,
                        voice_rate=chosen_rate,
                        tone_mode=tone_mode,
                        sound_mode=sound_mode,
                    )
                    if os.path.exists(output_file) and os.path.getsize(output_file) > 1024:
                        if not has_devanagari:
                            word_timings = self._restore_display_timings(orig_display_text, spoken_text, word_timings, output_file)
                        cues_n = len(self.last_voice_cues.get(int(job_id), []))
                        db.log("INFO", "VoiceEngine", f"VoiceStudio speech generated: {output_file.name} ({len(word_timings)} words, {cues_n} reaction SFX cues)")
                        return str(output_file), word_timings
                except Exception as vs_err:
                    if active_provider == "voicestudio":
                        raise RuntimeError(f"VoiceStudio synthesis failed (VOICE_PROVIDER=voicestudio): {vs_err}") from vs_err
                    db.log("WARNING", "VoiceEngine", f"VoiceStudio synthesis fallback ({vs_err}). Switching to EdgeTTS...")
            elif active_provider == "voicestudio":
                detail_hint = f" ({vs_status.get('error')})" if vs_status.get("error") else ""
                raise RuntimeError(
                    f"VoiceStudio requested (VOICE_PROVIDER=voicestudio) but backend at {vs_status.get('url')} "
                    f"is {vs_status.get('status')} (ready_to_speak=False){detail_hint}. "
                    f"Click 'VS Models' in Mission Control to install/license a TTS model (e.g. k2-fsa/OmniVoice), "
                    f"or switch Voice Provider to 'Auto' for EdgeTTS fallback."
                )

        # 1. Attempt dynamic beat-by-beat expressive male tonal synthesis first
        try:
            beats = self._split_expressive_beats(spoken_text, max_words_per_beat=int(prof.get("max_words_per_beat", 14)))
            if len(beats) >= 2:
                db.log(
                    "INFO",
                    "VoiceEngine",
                    f"Synthesizing man-style tonal voiceover with pauses & reactions for job #{job_id} ({len(beats)} beats, profile={prof['name']}, primary: {chosen_voice})...",
                )
                try:
                    loop = asyncio.get_event_loop()
                except RuntimeError:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)

                if loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor() as pool:
                        word_timings = pool.submit(
                            asyncio.run,
                            self._synthesize_tonal_async(
                                spoken_text,
                                output_file,
                                chosen_voice,
                                job_id,
                                pacing_profile=prof["name"],
                                visual_style=visual_style,
                                rate=chosen_rate,
                                pitch=chosen_pitch,
                                tone_mode=tone_mode,
                                sound_mode=sound_mode,
                            ),
                        ).result()
                else:
                    word_timings = loop.run_until_complete(
                        self._synthesize_tonal_async(
                            spoken_text,
                            output_file,
                            chosen_voice,
                            job_id,
                            pacing_profile=prof["name"],
                            visual_style=visual_style,
                            rate=chosen_rate,
                            pitch=chosen_pitch,
                            tone_mode=tone_mode,
                            sound_mode=sound_mode,
                        )
                    )

                if os.path.exists(output_file) and os.path.getsize(output_file) > 1024:
                    if not has_devanagari:
                        word_timings = self._restore_display_timings(orig_display_text, spoken_text, word_timings, output_file)
                    cues_n = len(self.last_voice_cues.get(int(job_id), []))
                    db.log("INFO", "VoiceEngine", f"Man-style tonal speech generated: {output_file.name} ({len(word_timings)} words, {cues_n} reaction SFX cues)")
                    return str(output_file), word_timings
        except Exception as tonal_err:
            db.log("WARNING", "VoiceEngine", f"Dynamic tonal synthesis fallback ({tonal_err}). Trying single-pass male synthesis...")

        # 2. Strictly male single-pass fallback ladder (zero female fallback)
        for v_curr in male_candidates:
            r_curr = chosen_rate if v_curr == chosen_voice else "+12%"
            p_curr = chosen_pitch if v_curr == chosen_voice else "+0Hz"
            if v_curr == "en-IN-PrabhatNeural":
                r_curr, p_curr = "+0%", "+0Hz"
            try:
                db.log("INFO", "VoiceEngine", f"Synthesizing single-pass male voiceover for job #{job_id} using {v_curr} ({r_curr})")
                try:
                    loop = asyncio.get_event_loop()
                except RuntimeError:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)

                if loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor() as pool:
                        word_timings = pool.submit(
                            asyncio.run,
                            self._synthesize_async(spoken_text, output_file, v_curr, r_curr, p_curr)
                        ).result()
                else:
                    word_timings = loop.run_until_complete(
                        self._synthesize_async(spoken_text, output_file, v_curr, r_curr, p_curr)
                    )

                if os.path.exists(output_file) and os.path.getsize(output_file) > 1024:
                    if not has_devanagari:
                        word_timings = self._restore_display_timings(orig_display_text, spoken_text, word_timings, output_file)
                    db.log("INFO", "VoiceEngine", f"Male speech generated successfully: {output_file.name} ({len(word_timings)} words timed)")
                    return str(output_file), word_timings
                else:
                    raise RuntimeError("Generated audio file is empty or below threshold size.")

            except Exception as e:
                last_exception = e
                db.log("WARNING", "VoiceEngine", f"Male synthesis with {v_curr} failed ({e}). Trying next male voice...")
                time.sleep(0.5)

        db.log("ERROR", "VoiceEngine", f"All male voice candidates exhausted for job #{job_id}: {last_exception}")
        raise last_exception

voice_engine = VoiceEngine()
