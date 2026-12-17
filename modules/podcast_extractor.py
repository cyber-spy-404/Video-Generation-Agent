from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests

import config
from config import CACHE_DIR
from modules.database import db


class PodcastExtractor:
    """
    Extracts metadata, chapters, timestamped transcripts, and viral highlight moments
    from YouTube podcast URLs for CyberShorts AI production.
    """

    YOUTUBE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")

    def __init__(self):
        self.cache_dir = CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def resolve_cookies_path() -> Optional[Path]:
        """Returns the first existing non-empty YouTube cookies.txt file path."""
        candidates = []
        cfg_val = getattr(config, "YOUTUBE_COOKIES_FILE", "") or ""
        if cfg_val:
            p = Path(cfg_val)
            candidates.append(p if p.is_absolute() else (config.BASE_DIR / p))
        candidates.append(config.STORAGE_DIR / "youtube_cookies.txt")
        candidates.append(config.BASE_DIR / "youtube_cookies.txt")
        for cand in candidates:
            try:
                if cand.exists() and cand.is_file() and cand.stat().st_size > 20:
                    return cand
            except Exception:
                continue
        return None

    @classmethod
    def _ydl_cookie_opts(cls) -> Dict[str, Any]:
        """Returns optional yt-dlp cookiefile configuration using a scratch copy so saved cookies are never truncated."""
        import shutil
        resolved = cls.resolve_cookies_path()
        if resolved:
            runtime_copy = CACHE_DIR / "yt_cookies_runtime.txt"
            try:
                runtime_copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(resolved, runtime_copy)
                return {"cookiefile": str(runtime_copy)}
            except Exception:
                return {"cookiefile": str(resolved)}
        return {}

    @classmethod
    def _ydl_common_opts(cls) -> Dict[str, Any]:
        """Returns shared yt-dlp options enabling Node.js JS runtime + EJS solver + cookies when present."""
        import shutil
        js_runtimes: Dict[str, Any] = {"deno": {}}
        node_bin = shutil.which("node") or (
            "/usr/local/bin/node" if os.path.exists("/usr/local/bin/node") else None
        )
        if node_bin:
            js_runtimes["node"] = {"path": node_bin}
        opts: Dict[str, Any] = {
            "js_runtimes": js_runtimes,
            "remote_components": {"ejs:github"},
        }
        proxy_url = (getattr(config, "YTDLP_PROXY", "") or "").strip()
        if proxy_url:
            opts["proxy"] = proxy_url
        opts.update(cls._ydl_cookie_opts())
        return opts

    @classmethod
    def get_cookies_status(cls) -> Dict[str, Any]:
        """Returns sanitized status of server-side YouTube cookies (never exposes secret cookie contents)."""
        resolved = cls.resolve_cookies_path()
        if not resolved:
            return {"configured": False, "signed_in": False, "path": str(config.STORAGE_DIR / "youtube_cookies.txt"), "cookie_count": 0}
        try:
            lines = [ln for ln in resolved.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip() and not ln.strip().startswith("#")]
            names = set()
            for ln in lines:
                parts = ln.split("\t")
                if len(parts) >= 6:
                    names.add(parts[5].strip())
            auth_keys = {"SAPISID", "SID", "HSID", "SSID", "APISID", "LOGIN_INFO", "__Secure-1PSID", "__Secure-3PSID"}
            signed_in = bool(names & auth_keys)
            return {"configured": len(lines) > 0, "signed_in": signed_in, "path": resolved.name, "cookie_count": len(lines)}
        except Exception:
            return {"configured": False, "signed_in": False, "path": str(config.STORAGE_DIR / "youtube_cookies.txt"), "cookie_count": 0}

    @classmethod
    def save_cookies_text(cls, raw_text: str) -> Dict[str, Any]:
        """Validates and persists Netscape-format YouTube cookies to storage/youtube_cookies.txt."""
        text = (raw_text or "").strip()
        if not text:
            raise ValueError("Paste your Netscape-format cookies.txt content or upload a cookies.txt file.")
        data_lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        yt_lines = [ln for ln in data_lines if "\t" in ln and ("youtube.com" in ln or "google.com" in ln)]
        if not yt_lines:
            raise ValueError("Invalid cookies format. Export Netscape cookies.txt while signed in to YouTube (must contain tab-separated youtube.com entries).")
        target = config.STORAGE_DIR / "youtube_cookies.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not text.startswith("#"):
            text = "# Netscape HTTP Cookie File\n" + text
        target.write_text(text + "\n", encoding="utf-8")
        try:
            os.chmod(target, 0o600)
        except Exception:
            pass
        status = cls.get_cookies_status()
        if not status.get("signed_in"):
            db.log("WARNING", "PodcastExtractor", "Saved YouTube cookies contain no signed-in Google/YouTube auth tokens (SID/SAPISID/LOGIN_INFO).")
        return status

    @classmethod
    def clear_cookies(cls) -> bool:
        """Removes stored server YouTube cookies files."""
        removed = False
        for cand in (config.STORAGE_DIR / "youtube_cookies.txt", config.BASE_DIR / "youtube_cookies.txt"):
            try:
                if cand.exists():
                    cand.unlink()
                    removed = True
            except Exception:
                pass
        return removed

    @classmethod
    def extract_video_id(cls, url: str) -> Optional[str]:
        """Extracts an 11-character YouTube video ID from standard, short, live, or embed URLs."""
        if not url or not isinstance(url, str):
            return None
        raw = url.strip()
        if cls.YOUTUBE_ID_PATTERN.match(raw):
            return raw

        try:
            parsed = urlparse(raw)
        except Exception:
            return None

        host = (parsed.netloc or "").lower()
        path = parsed.path or ""

        if "youtu.be" in host:
            candidate = path.strip("/").split("/")[0]
            return candidate if cls.YOUTUBE_ID_PATTERN.match(candidate) else None

        if "youtube.com" in host or "youtube-nocookie.com" in host:
            qs = parse_qs(parsed.query)
            if "v" in qs and qs["v"]:
                candidate = qs["v"][0]
                if cls.YOUTUBE_ID_PATTERN.match(candidate):
                    return candidate
            for prefix in ("/shorts/", "/live/", "/embed/", "/v/"):
                if path.startswith(prefix):
                    candidate = path[len(prefix):].split("/")[0]
                    if cls.YOUTUBE_ID_PATTERN.match(candidate):
                        return candidate

        return None

    @classmethod
    def is_youtube_url(cls, url: str) -> bool:
        return cls.extract_video_id(url) is not None

    @classmethod
    def extract_start_seconds(cls, url: str) -> Optional[float]:
        """Extracts optional ?t= or &start= offset (seconds or 1h2m3s) from a shared YouTube URL."""
        if not url or not isinstance(url, str):
            return None
        try:
            parsed = urlparse(url.strip())
            qs = parse_qs(parsed.query)
            raw_t = (qs.get("t") or qs.get("start") or [None])[0]
            if not raw_t and parsed.fragment:
                frag_qs = parse_qs(parsed.fragment)
                raw_t = (frag_qs.get("t") or [None])[0]
            if not raw_t:
                return None
            raw_s = str(raw_t).strip().lower()
            if re.match(r"^\d+(?:\.\d+)?s?$", raw_s):
                return float(raw_s.rstrip("s"))
            m = re.match(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?$", raw_s)
            if m and any(m.groups()):
                hrs = int(m.group(1) or 0)
                mins = int(m.group(2) or 0)
                secs = float(m.group(3) or 0.0)
                return round(hrs * 3600 + mins * 60 + secs, 2)
        except Exception:
            pass
        return None

    @staticmethod
    def format_timestamp(seconds: float) -> str:
        """Formats seconds into MM:SS or HH:MM:SS."""
        total = max(0, int(round(seconds)))
        hrs, rem = divmod(total, 3600)
        mins, secs = divmod(rem, 60)
        if hrs > 0:
            return f"{hrs:02d}:{mins:02d}:{secs:02d}"
        return f"{mins:02d}:{secs:02d}"

    @staticmethod
    def parse_timestamp(ts_str: Optional[str]) -> Optional[float]:
        """Parses seconds, MM:SS, or HH:MM:SS into float seconds."""
        if ts_str is None:
            return None
        raw = str(ts_str).strip()
        if not raw:
            return None
        if re.match(r"^\d+(?:\.\d+)?$", raw):
            return float(raw)
        parts = raw.split(":")
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return None
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        if len(nums) == 3:
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
        return None

    @staticmethod
    def parse_time_range(range_str: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
        """Parses '12:30-18:45' or '12:30 to 18:45' into (start_sec, end_sec)."""
        if not range_str or not str(range_str).strip():
            return None, None
        cleaned = str(range_str).strip()
        parts = re.split(r"\s*(?:-|to)\s*", cleaned, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) == 1:
            return PodcastExtractor.parse_timestamp(parts[0]), None
        return PodcastExtractor.parse_timestamp(parts[0]), PodcastExtractor.parse_timestamp(parts[1])

    @staticmethod
    def _parse_vtt_timestamp(ts: str) -> float:
        """Converts WebVTT timestamp (HH:MM:SS.mmm or MM:SS.mmm) to seconds."""
        ts = ts.strip().replace(",", ".")
        parts = ts.split(":")
        if len(parts) == 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return float(parts[0]) * 60 + float(parts[1])
        return float(parts[0])

    @classmethod
    def _parse_vtt_text(cls, vtt_content: str) -> List[Dict[str, Any]]:
        """Parses WebVTT captions into clean, deduplicated timestamped segments."""
        segments: List[Dict[str, Any]] = []
        time_re = re.compile(
            r"((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})"
        )
        lines = vtt_content.splitlines()
        i = 0
        last_clean = ""

        while i < len(lines):
            line = lines[i].strip()
            match = time_re.search(line)
            if not match:
                i += 1
                continue

            start_sec = cls._parse_vtt_timestamp(match.group(1))
            end_sec = cls._parse_vtt_timestamp(match.group(2))
            i += 1

            text_lines = []
            while i < len(lines) and lines[i].strip() != "":
                raw_line = lines[i].strip()
                # Strip inline WebVTT tags like <00:01:02.300><c>word</c>
                clean_line = re.sub(r"<[^>]+>", "", raw_line)
                clean_line = re.sub(r"\s+", " ", clean_line).strip()
                if clean_line:
                    text_lines.append(clean_line)
                i += 1

            joined = " ".join(text_lines).strip()
            # Deduplicate rolling YouTube auto-captions
            if joined and joined != last_clean:
                if last_clean and joined.startswith(last_clean):
                    delta = joined[len(last_clean):].strip()
                    if delta:
                        segments.append({"start": round(start_sec, 2), "end": round(end_sec, 2), "text": delta})
                else:
                    segments.append({"start": round(start_sec, 2), "end": round(end_sec, 2), "text": joined})
                last_clean = joined
            i += 1

        return segments

    @staticmethod
    def _parse_json3_text(json3_content: str) -> List[Dict[str, Any]]:
        """Parses YouTube json3 caption payloads into timestamped segments."""
        try:
            data = json.loads(json3_content)
        except Exception:
            return []

        segments: List[Dict[str, Any]] = []
        for event in data.get("events", []):
            segs = event.get("segs")
            if not segs:
                continue
            start_ms = event.get("tStartMs", 0)
            dur_ms = event.get("dDurationMs", 2000)
            words_list: List[Dict[str, Any]] = []
            text_parts: List[str] = []

            for idx, s in enumerate(segs):
                tok = (s.get("utf8") or "").replace("\n", " ").strip()
                if not tok:
                    continue
                text_parts.append(tok)
                w_off_ms = s.get("tOffsetMs", 0)
                w_start = (start_ms + w_off_ms) / 1000.0
                # Estimate word end from next token offset or event end
                next_off_ms = dur_ms
                for nxt in segs[idx + 1:]:
                    if (nxt.get("utf8") or "").strip():
                        next_off_ms = nxt.get("tOffsetMs", dur_ms)
                        break
                w_end = max(w_start + 0.08, (start_ms + next_off_ms) / 1000.0)
                for sub_w in tok.split():
                    words_list.append({
                        "word": sub_w,
                        "start": round(w_start, 3),
                        "end": round(w_end, 3)
                    })

            text = re.sub(r"\s+", " ", " ".join(text_parts)).strip()
            if not text:
                continue
            segments.append({
                "start": round(start_ms / 1000.0, 2),
                "end": round((start_ms + dur_ms) / 1000.0, 2),
                "text": text,
                "words": words_list
            })
        return segments

    def _fetch_subtitles_from_info(self, info: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        """Attempts to download and parse YouTube subtitles or auto-captions directly from yt-dlp info."""
        preferred_langs = ["en", "en-orig", "en-US", "en-GB", "hi", "hi-orig"]
        sources = [
            ("subtitles", info.get("subtitles") or {}),
            ("auto_captions", info.get("automatic_captions") or {})
        ]

        for source_label, track_map in sources:
            if not isinstance(track_map, dict):
                continue
            # Build ordered list of candidate language keys
            lang_keys = [lang for lang in preferred_langs if lang in track_map]
            for lang in track_map.keys():
                if lang not in lang_keys and (lang.startswith("en") or lang.startswith("hi")):
                    lang_keys.append(lang)

            for lang in lang_keys:
                formats = track_map.get(lang) or []
                # Prefer json3 or vtt
                sorted_formats = sorted(
                    formats,
                    key=lambda f: 0 if f.get("ext") == "json3" else (1 if f.get("ext") == "vtt" else 2)
                )
                for fmt in sorted_formats:
                    sub_url = fmt.get("url")
                    ext = fmt.get("ext", "")
                    if not sub_url or ext not in ("json3", "vtt", "srv1"):
                        continue
                    try:
                        hdrs = {
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                            "Accept-Language": "en-US,en;q=0.9",
                            "Referer": "https://www.youtube.com/",
                        }
                        resp = requests.get(sub_url, headers=hdrs, timeout=15)
                        if resp.status_code == 429:
                            return [], "rate_limited_429"
                        if resp.status_code != 200 or not resp.text:
                            continue
                        if ext == "json3":
                            parsed = self._parse_json3_text(resp.text)
                        else:
                            parsed = self._parse_vtt_text(resp.text)
                        if parsed:
                            return parsed, f"youtube_{source_label} ({lang}/{ext})"
                    except Exception:
                        continue
        return [], "none"

    def extract_podcast_data(
        self,
        url: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Extracts podcast metadata, chapters, and timestamped transcript from a YouTube URL.
        Never downloads full heavy video; prioritizes YouTube captions and falls back to Whisper/chapters.
        """
        video_id = self.extract_video_id(url)
        if not video_id:
            raise ValueError("Invalid YouTube URL. Please provide a valid youtube.com or youtu.be podcast link.")

        canonical_url = f"https://www.youtube.com/watch?v={video_id}"
        db.log("INFO", "PodcastExtractor", f"Inspecting YouTube podcast: {canonical_url}")

        info: Dict[str, Any] = {}
        bot_blocked = False
        try:
            import yt_dlp
            ydl_opts = {
                "skip_download": True,
                "ignore_no_formats_error": True,
                "quiet": True,
                "no_warnings": True,
                "writesubtitles": True,
                "writeautomaticsub": True,
            }
            ydl_opts.update(self._ydl_common_opts())
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(canonical_url, download=False) or {}
        except Exception as e:
            err_str = str(e)
            if "not a bot" in err_str.lower() or "use --cookies" in err_str.lower():
                bot_blocked = True
            db.log("WARNING", "PodcastExtractor", f"yt-dlp metadata warning for {video_id}: {e}")

        if bot_blocked and not (info.get("formats") or []):
            ck_stat = self.get_cookies_status()
            if ck_stat.get("configured") and not ck_stat.get("signed_in"):
                raise ValueError(
                    "Uploaded cookies.txt has no signed-in YouTube session (missing SID/SAPISID/LOGIN_INFO). "
                    "Sign in to youtube.com in Incognito first, re-export cookies.txt, and save it in More Options."
                )
            if ck_stat.get("configured"):
                raise ValueError(
                    "YouTube rejected/blocked requests from this cloud server IP even with cookies ('Sign in to confirm you're not a bot'). "
                    "Either export fresh Incognito cookies, configure YTDLP_PROXY in .env, or run Podcast Shorts locally on your PC."
                )
            raise ValueError(
                "YouTube requires sign-in cookies from this cloud server IP ('Sign in to confirm you're not a bot'). "
                "Open 'More Options -> YouTube Authentication Cookies' above to upload/paste your youtube_cookies.txt, then retry."
            )

        title = info.get("title") or f"YouTube Podcast ({video_id})"
        channel = info.get("uploader") or info.get("channel") or "YouTube Podcast"
        duration = float(info.get("duration") or 0)
        description = info.get("description") or ""
        thumbnail = info.get("thumbnail") or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
        raw_chapters = info.get("chapters") or []
        chapters = [
            {
                "title": ch.get("title", "Chapter"),
                "start": float(ch.get("start_time", 0)),
                "end": float(ch.get("end_time", 0))
            }
            for ch in raw_chapters
            if ch.get("title")
        ]

        # Tier 1: Fast caption extraction from YouTube subtitles/auto-captions
        segments, transcript_source = self._fetch_subtitles_from_info(info)

        # Tier 2: Whisper transcription fallback if captions are unavailable
        if not segments:
            try:
                from modules.yt_researcher import media_extractor
                audio_file = media_extractor.download_audio_track(canonical_url, output_name=f"podcast_{video_id}.mp3")
                if audio_file:
                    trans = media_extractor.transcribe_audio(audio_file)
                    if trans and trans.get("word_timings"):
                        words = trans["word_timings"]
                        chunk_size = 14
                        for idx in range(0, len(words), chunk_size):
                            grp = words[idx:idx + chunk_size]
                            segments.append({
                                "start": grp[0]["start"],
                                "end": grp[-1]["end"],
                                "text": " ".join(w["word"] for w in grp)
                            })
                        transcript_source = "whisper_audio_transcription"
                    try:
                        if os.path.exists(audio_file):
                            os.remove(audio_file)
                    except Exception:
                        pass
            except Exception as w_err:
                db.log("WARNING", "PodcastExtractor", f"Whisper fallback skipped: {w_err}")

        # Tier 3: Chapters / description fallback so production never crashes
        if not segments:
            if chapters:
                for ch in chapters:
                    segments.append({
                        "start": ch["start"],
                        "end": ch["end"] if ch["end"] > ch["start"] else ch["start"] + 45.0,
                        "text": f"Podcast chapter discussion on {ch['title']}."
                    })
                transcript_source = "youtube_chapters_fallback"
            else:
                desc_lines = [ln.strip() for ln in description.splitlines() if len(ln.strip()) > 20][:12]
                cur_t = 0.0
                for ln in desc_lines:
                    segments.append({"start": cur_t, "end": cur_t + 30.0, "text": ln})
                    cur_t += 30.0
                if not segments:
                    segments.append({"start": 0.0, "end": 45.0, "text": f"{title} by {channel}."})
                transcript_source = "metadata_description_fallback"

        # Apply optional user time window
        start_sec = self.parse_timestamp(start_time)
        end_sec = self.parse_timestamp(end_time)
        if start_sec is not None or end_sec is not None:
            filtered = [
                seg for seg in segments
                if (start_sec is None or seg["end"] >= start_sec)
                and (end_sec is None or seg["start"] <= end_sec)
            ]
            if filtered:
                segments = filtered

        db.log(
            "INFO",
            "PodcastExtractor",
            f"Extracted '{title[:45]}' ({self.format_timestamp(duration)}) | {len(segments)} segments via {transcript_source}"
        )

        persons = self.extract_speakers(title, channel, description, segments)

        return {
            "video_id": video_id,
            "url": canonical_url,
            "title": title,
            "channel": channel,
            "persons": persons,
            "persons_label": " & ".join(persons) if persons else channel,
            "duration": duration,
            "duration_str": self.format_timestamp(duration),
            "description": description,
            "thumbnail": thumbnail,
            "chapters": chapters,
            "segments": segments,
            "transcript_source": transcript_source,
            "tags": info.get("tags") or []
        }

    @staticmethod
    def extract_speakers(
        title: str,
        channel: str,
        description: str = "",
        segments: Optional[List[Dict[str, Any]]] = None
    ) -> List[str]:
        """
        Extracts featured podcast persons / speakers (host & guests) from title, channel, and description.
        """
        candidates: List[str] = []
        clean_title = title or ""

        # Common podcast guest/host patterns in YouTube titles (case-sensitive on captured names)
        patterns = [
            r"\b(?i:ft\.?|feat\.?|featuring|with|interviews?)\s+([A-Z][A-Za-z0-9.\-]+(?:\s+[A-Z][A-Za-z0-9.\-]+){0,2})",
            r"(?i:guest|speaker|hosted by|host)\s*[:\-]\s*([A-Z][A-Za-z0-9.\-]+(?:\s+[A-Z][A-Za-z0-9.\-]+){0,2})",
            r"^\s*([A-Z][A-Za-z.\-]+(?:\s+[A-Z][A-Za-z.\-]+){1,2})\s*(?:\||:|—|-|–)",
            r"(?:\||—|-|–)\s*([A-Z][A-Za-z.\-]+(?:\s+[A-Z][A-Za-z.\-]+){1,2})\s*(?:\||$)",
        ]
        for source_text in [clean_title, (description or "")[:700]]:
            for pat in patterns:
                for m in re.finditer(pat, source_text):
                    name = re.sub(r"\s+", " ", m.group(1)).strip(" ,.|:-")
                    if 3 <= len(name) <= 36 and name.lower() not in (
                        "podcast", "episode", "full episode", "youtube", "shorts", "official", "hindi", "english"
                    ):
                        if name not in candidates:
                            candidates.append(name)

        if channel and channel not in candidates:
            candidates.insert(0, channel)

        return candidates[:3] if candidates else ["Podcast Host & Guest"]

    def _build_transcript_context(self, podcast_data: Dict[str, Any], max_chars: int = 16000) -> str:
        """Samples and formats timestamped transcript lines evenly across the podcast episode."""
        segments = podcast_data.get("segments") or []
        if not segments:
            return podcast_data.get("title", "")

        lines = [f"[{self.format_timestamp(s['start'])}] {s['text']}" for s in segments]
        full_text = "\n".join(lines)
        if len(full_text) <= max_chars:
            return full_text

        # Sample evenly across intro, middle, and late podcast segments
        num_buckets = 6
        bucket_size = max(1, len(lines) // num_buckets)
        per_bucket_chars = max_chars // num_buckets
        sampled_chunks: List[str] = []

        for b in range(num_buckets):
            start_i = b * bucket_size
            end_i = len(lines) if b == num_buckets - 1 else (b + 1) * bucket_size
            chunk = []
            acc = 0
            for ln in lines[start_i:end_i]:
                if acc + len(ln) + 1 > per_bucket_chars:
                    break
                chunk.append(ln)
                acc += len(ln) + 1
            if chunk:
                sampled_chunks.append("\n".join(chunk))

        return "\n...\n".join(sampled_chunks)

    @staticmethod
    def _trim_at_word(text: str, max_len: int) -> str:
        """Truncates text cleanly on a word boundary without cutting words in half."""
        cleaned = re.sub(r"\s+", " ", (text or "")).strip()
        if len(cleaned) <= max_len:
            return cleaned
        cut = cleaned[:max_len].rsplit(" ", 1)[0].strip()
        return cut if cut else cleaned[:max_len]

    def _detect_category(self, text: str) -> str:
        """Maps podcast segment text to content tracks using whole-word boundaries."""
        low = text.lower()
        cyber_pat = r"\b(hack|hacker|hackers|cyber|cybersecurity|breach|exploit|malware|ransomware|phishing|spyware|scam|infosec|pentest)\b"
        ai_pat = r"\b(ai|gpt|llm|llms|deepseek|openai|anthropic|claude|gemini|neural|microchip|semiconductor|chatgpt|artificial intelligence)\b"
        if re.search(cyber_pat, low):
            return "Offensive Cybersecurity"
        if re.search(ai_pat, low):
            return "Frontier AI"
        return "Podcast Highlight"

    def _mine_highlights_with_llm(
        self,
        podcast_data: Dict[str, Any],
        clip_count: int,
        focus_topic: str = ""
    ) -> Optional[List[Dict[str, Any]]]:
        """Uses FreeLLMAPI or Gemini multi-key rotation to pick the most viral podcast moments."""
        from modules.scriptwriter import GEMINI_MODELS, scriptwriter

        transcript_ctx = self._build_transcript_context(podcast_data)
        chapters = podcast_data.get("chapters") or []
        chapters_txt = "\n".join(
            f"- {self.format_timestamp(c['start'])} - {self.format_timestamp(c['end'])}: {c['title']}"
            for c in chapters[:20]
        ) or "No explicit chapters"

        focus_note = f"\nUSER FOCUS PRIORITY: Prioritize moments closely related to: '{focus_topic}'." if focus_topic else ""

        prompt = f"""You are an elite viral YouTube Shorts & Instagram Reels producer (alex.cyberx / The Spy style).
Analyze this YouTube podcast episode and extract the {clip_count} MOST VIRAL, self-contained 35-to-55 second insights/stories.
{focus_note}

PODCAST TITLE: {podcast_data['title']}
HOST / CHANNEL: {podcast_data['channel']}
DURATION: {podcast_data['duration_str']}
CHAPTERS:
{chapters_txt}

TIMESTAMPED TRANSCRIPT:
{transcript_ctx}

For each of the {clip_count} clips, return a JSON array of objects with EXACT keys:
[
  {{
    "title": "Punchy 50-char viral title with #Shorts",
    "start_sec": 120,
    "end_sec": 170,
    "virality_score": 94,
    "why_viral": "1-sentence explanation of why this hooks viewers",
    "category": "Frontier AI" or "Offensive Cybersecurity" or "Podcast Highlight",
    "key_takeaway": "2-3 sentence summary of the exact insight, numbers, or story from this clip",
    "transcript_excerpt": "Verbatim/condensed spoken quotes from this podcast window",
    "hook_en": "Shocking 0-2s English opening hook",
    "hook_hinglish": "Conversational Hinglish opening hook (e.g. Suno, ...)"
  }}
]
Output valid JSON array only. Ensure start_sec and end_sec are distinct non-overlapping windows within the podcast."""

        # 1. Try FreeLLMAPI if configured
        if config.FREELLMAPI_ENABLED and (
            config.FREELLMAPI_API_KEY
            or "localhost" in config.FREELLMAPI_BASE_URL
            or "127.0.0.1" in config.FREELLMAPI_BASE_URL
        ):
            try:
                url = f"{config.FREELLMAPI_BASE_URL}/chat/completions"
                headers = {"Content-Type": "application/json"}
                if config.FREELLMAPI_API_KEY:
                    headers["Authorization"] = f"Bearer {config.FREELLMAPI_API_KEY}"
                payload = {
                    "model": config.FREELLMAPI_MODEL or "auto",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.6,
                }
                resp = requests.post(url, json=payload, headers=headers, timeout=30)
                if resp.status_code == 200:
                    raw = resp.json()["choices"][0]["message"]["content"]
                    parsed = self._parse_json_array(raw)
                    if parsed:
                        return parsed
            except Exception as fe:
                db.log("WARNING", "PodcastExtractor", f"FreeLLMAPI highlight mining failed: {fe}")

        # 2. Try Gemini API keys
        if scriptwriter.keys:
            attempts = 0
            while attempts < len(scriptwriter.keys):
                api_key = scriptwriter.get_active_key()
                for model in GEMINI_MODELS:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                    payload = {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.6, "responseMimeType": "application/json"}
                    }
                    try:
                        resp = requests.post(url, json=payload, timeout=30)
                        if resp.status_code == 200:
                            raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                            parsed = self._parse_json_array(raw)
                            if parsed:
                                return parsed
                    except Exception:
                        pass
                scriptwriter.rotate_to_next_key(reason="Podcast highlight mining fallback")
                attempts += 1

        return None

    @staticmethod
    def _parse_json_array(raw_text: str) -> Optional[List[Dict[str, Any]]]:
        cleaned = re.sub(r"^```(?:json)?\s*", "", (raw_text or "").strip(), flags=re.MULTILINE)
        cleaned = re.sub(r"```\s*$", "", cleaned.strip(), flags=re.MULTILINE)
        try:
            obj = json.loads(cleaned)
            if isinstance(obj, dict):
                for key in ("highlights", "clips", "shorts", "items"):
                    if isinstance(obj.get(key), list):
                        return obj[key]
                return [obj]
            if isinstance(obj, list):
                return obj
        except Exception:
            match = re.search(r"\[.*\]", cleaned, flags=re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except Exception:
                    return None
        return None

    def _mine_highlights_procedural(
        self,
        podcast_data: Dict[str, Any],
        clip_count: int,
        focus_topic: str = ""
    ) -> List[Dict[str, Any]]:
        """
        Zero-failure highlight miner: scores transcript windows by hook/story density,
        focus keywords, and chapter boundaries to guarantee great non-overlapping clips.
        """
        segments = podcast_data.get("segments") or []
        chapters = podcast_data.get("chapters") or []
        title = podcast_data.get("title", "Podcast Insight")
        channel = podcast_data.get("channel", "Podcast")

        power_words = {
            "secret": 4, "truth": 4, "mistake": 4, "never": 3, "hack": 5, "ai": 4,
            "million": 4, "billion": 4, "crore": 4, "danger": 5, "warning": 4,
            "money": 3, "build": 2, "future": 3, "shocking": 5, "why": 2, "how": 2,
            "exposed": 5, "scam": 5, "security": 4, "algorithm": 3, "brain": 3,
            "reason": 2, "problem": 3, "biggest": 4, "first": 2, "free": 3
        }
        focus_terms = [w.lower() for w in re.findall(r"\w+", focus_topic or "") if len(w) > 2]

        # Build ~45-second sliding windows across segments
        windows: List[Dict[str, Any]] = []
        n = len(segments)
        i = 0
        while i < n:
            w_start = segments[i]["start"]
            w_texts = []
            j = i
            while j < n and (segments[j]["end"] - w_start) < 48.0:
                w_texts.append(segments[j]["text"])
                j += 1
            if j == i:
                w_texts.append(segments[i]["text"])
                j = i + 1
            w_end = max(segments[j - 1]["end"], w_start + 35.0)
            joined = " ".join(w_texts).strip()
            low = joined.lower()

            score = 65 + min(15, len(joined.split()) // 8)
            for pw, pts in power_words.items():
                if pw in low:
                    score += pts
            for ft in focus_terms:
                if ft in low:
                    score += 12
            if "?" in joined:
                score += 4

            # Find matching chapter label if available
            ch_title = ""
            for ch in chapters:
                if ch["start"] <= w_start <= (ch["end"] or w_start + 120):
                    ch_title = ch["title"]
                    break

            windows.append({
                "start_sec": round(w_start, 1),
                "end_sec": round(w_end, 1),
                "score": min(99, score),
                "text": joined,
                "chapter": ch_title
            })
            # Advance by half window to avoid near-duplicate overlap
            i = max(i + 1, j - 1) if j - i > 2 else j

        # Pick top non-overlapping windows
        windows.sort(key=lambda w: w["score"], reverse=True)
        chosen: List[Dict[str, Any]] = []
        for win in windows:
            if len(chosen) >= clip_count:
                break
            overlaps = any(
                not (win["end_sec"] <= c["start_sec"] + 5 or win["start_sec"] >= c["end_sec"] - 5)
                for c in chosen
            )
            if not overlaps or len(windows) <= clip_count:
                chosen.append(win)

        if not chosen:
            chosen = [{
                "start_sec": 0.0,
                "end_sec": min(45.0, podcast_data.get("duration") or 45.0),
                "score": 88,
                "text": podcast_data.get("description", "")[:350] or title,
                "chapter": ""
            }]

        chosen.sort(key=lambda c: c["start_sec"])

        highlights: List[Dict[str, Any]] = []
        for idx, c in enumerate(chosen, start=1):
            s_sec, e_sec, verbatim = self._snap_to_segment_boundaries(segments, c["start_sec"], c["end_sec"])
            excerpt = self._trim_at_word(verbatim or c["text"], 380)
            topic_head = c["chapter"] or " ".join(excerpt.split()[:7]) or title[:40]
            clean_head = self._trim_at_word(re.sub(r"[^\w\s\-:']", "", topic_head), 46)
            cat = self._detect_category(excerpt + " " + title)
            highlights.append({
                "clip_index": idx,
                "title": f"{clean_head} #Shorts",
                "start_sec": s_sec,
                "end_sec": e_sec,
                "start_mmss": self.format_timestamp(s_sec),
                "end_mmss": self.format_timestamp(e_sec),
                "virality_score": c["score"],
                "why_viral": f"High-density insight from {channel} ({self.format_timestamp(s_sec)}–{self.format_timestamp(e_sec)})",
                "category": cat,
                "key_takeaway": excerpt,
                "transcript_excerpt": excerpt,
                "hook_en": f"Most people miss this brutal truth on {channel}: {clean_head}.",
                "hook_hinglish": f"Suno, {channel} ke is podcast mein ek crazy reality reveal hui hai."
            })

        return highlights

    @staticmethod
    def _snap_to_segment_boundaries(
        segments: List[Dict[str, Any]],
        start_sec: float,
        end_sec: float,
        min_dur: float = 28.0,
        max_dur: float = 58.0
    ) -> Tuple[float, float, str]:
        """
        Snaps a clip window to complete spoken sentences/thoughts on BOTH start and end,
        so the resulting Short never begins or cuts off mid-sentence.
        """
        if not segments:
            return round(start_sec, 1), round(max(start_sec + min_dur, end_sec), 1), ""

        best_idx = min(range(len(segments)), key=lambda i: abs(segments[i]["start"] - start_sec))

        # 1. Walk backward/forward slightly around best_idx to land on a true sentence start
        start_idx = best_idx
        for offset in (0, -1, 1, -2, 2, -3, 3, -4):
            cand = best_idx + offset
            if not (0 <= cand < len(segments)):
                continue
            if abs(segments[cand]["start"] - start_sec) > 10.0:
                continue
            txt = segments[cand]["text"].strip()
            prev_ends_sentence = (
                cand == 0
                or segments[cand - 1]["text"].strip().endswith((".", "!", "?", "।"))
                or (segments[cand]["start"] - segments[cand - 1]["end"] >= 0.45)
            )
            if prev_ends_sentence and txt and (txt[0].isupper() or not txt[0].isascii()):
                start_idx = cand
                break

        snapped_start = float(segments[start_idx]["start"])
        target_end = min(snapped_start + max_dur - 2.0, max(snapped_start + min_dur, float(end_sec)))

        # 2. Walk forward until we hit target_end AND complete the current sentence/thought
        chosen_texts = []
        snapped_end = snapped_start
        for k in range(start_idx, len(segments)):
            seg = segments[k]
            chosen_texts.append(seg["text"])
            snapped_end = float(seg["end"])
            dur_so_far = snapped_end - snapped_start

            if dur_so_far >= max_dur:
                break
            if dur_so_far >= (target_end - snapped_start):
                seg_txt = seg["text"].strip()
                has_pause = (k + 1 < len(segments)) and (segments[k + 1]["start"] - seg["end"] >= 0.40)
                if seg_txt.endswith((".", "!", "?", "।")) or has_pause:
                    break

        # Add 0.35s trailing breathing room so the final syllable never clips
        snapped_end = min(snapped_start + max_dur, max(snapped_end + 0.35, snapped_start + min_dur))
        return round(snapped_start, 2), round(snapped_end, 2), " ".join(chosen_texts).strip()

    def extract_viral_highlights(
        self,
        podcast_data: Dict[str, Any],
        clip_count: int = 3,
        focus_topic: str = ""
    ) -> List[Dict[str, Any]]:
        """Extracts 1..5 viral highlight moments from parsed podcast data."""
        clip_count = max(1, min(5, int(clip_count or 1)))
        llm_results = self._mine_highlights_with_llm(podcast_data, clip_count, focus_topic)
        segments = podcast_data.get("segments") or []

        if llm_results:
            normalized: List[Dict[str, Any]] = []
            max_dur = float(podcast_data.get("duration") or 36000)
            for idx, item in enumerate(llm_results[:clip_count], start=1):
                s_sec = float(item.get("start_sec") or 0)
                e_sec = float(item.get("end_sec") or (s_sec + 45))
                if max_dur > 0:
                    s_sec = max(0.0, min(s_sec, max(0.0, max_dur - 20)))
                    e_sec = max(s_sec + 25.0, min(e_sec, max_dur))
                s_sec, e_sec, verbatim = self._snap_to_segment_boundaries(segments, s_sec, e_sec)
                normalized.append({
                    "clip_index": idx,
                    "title": str(item.get("title") or f"Podcast Viral Insight #{idx} #Shorts")[:80],
                    "start_sec": s_sec,
                    "end_sec": e_sec,
                    "start_mmss": self.format_timestamp(s_sec),
                    "end_mmss": self.format_timestamp(e_sec),
                    "virality_score": int(item.get("virality_score") or 90),
                    "why_viral": str(item.get("why_viral") or "High-retention podcast insight"),
                    "category": str(item.get("category") or self._detect_category(str(item))),
                    "key_takeaway": str(item.get("key_takeaway") or verbatim or item.get("transcript_excerpt") or ""),
                    "transcript_excerpt": verbatim or str(item.get("transcript_excerpt") or item.get("key_takeaway") or ""),
                    "hook_en": str(item.get("hook_en") or ""),
                    "hook_hinglish": str(item.get("hook_hinglish") or "")
                })
            if normalized:
                return normalized

        return self._mine_highlights_procedural(podcast_data, clip_count, focus_topic)

    def download_raw_segment(
        self,
        url: str,
        start_sec: float,
        end_sec: float,
        job_id: int,
        with_audio: bool = False
    ) -> Optional[str]:
        """Downloads only the [start_sec, end_sec] window from a YouTube podcast without downloading the whole episode."""
        video_id = self.extract_video_id(url)
        if not video_id:
            return None

        ext = "mp4"
        raw_seg = self.cache_dir / f"podcast_raw_{job_id}.{ext}"
        canonical_url = f"https://www.youtube.com/watch?v={video_id}"

        s_t = max(0.0, float(start_sec))
        dur = max(12.0, float(end_sec - s_t) if end_sec > s_t else 45.0)
        e_t = s_t + dur

        try:
            import yt_dlp
            fmt_primary = (
                "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
                if with_audio
                else "bestvideo[height<=1080][ext=mp4]/bestvideo[height<=1080]/best[height<=1080]/best"
            )
            for leftover in self.cache_dir.glob(f"podcast_raw_{job_id}*"):
                try:
                    leftover.unlink()
                except Exception:
                    pass

            # Attempt 1: fast partial range fetch via yt-dlp download_ranges
            range_opts = {
                "format": fmt_primary,
                "outtmpl": str(raw_seg),
                "download_ranges": yt_dlp.utils.download_range_func(None, [(s_t, e_t)]),
                "force_keyframes_at_cuts": True,
                "merge_output_format": "mp4",
                "hls_prefer_native": True,
                "retries": 2,
                "fragment_retries": 2,
                "quiet": True,
                "no_warnings": True,
                "overwrites": True,
            }
            range_opts.update(self._ydl_common_opts())
            try:
                with yt_dlp.YoutubeDL(range_opts) as ydl:
                    ydl.download([canonical_url])
            except Exception as range_err:
                db.log("WARNING", "PodcastExtractor", f"Range fetch skipped for job #{job_id} ({range_err}); switching to native download + local trim...")

            if raw_seg.exists() and raw_seg.stat().st_size > 10000:
                return str(raw_seg)

            # Attempt 2: Pure Python HTTP download (avoids static ffmpeg HTTPS SIGSEGV/-11) + local ffmpeg trim
            for leftover in self.cache_dir.glob(f"podcast_raw_{job_id}*"):
                try:
                    leftover.unlink()
                except Exception:
                    pass
            full_tmp_tpl = str(self.cache_dir / f"podcast_full_{job_id}.%(ext)s")
            full_fmt = (
                "best[height<=720][ext=mp4][protocol^=http]/best[height<=720][ext=mp4]/best[ext=mp4]/best"
                if with_audio
                else "best[height<=720][ext=mp4][protocol^=http]/bestvideo[height<=720][ext=mp4][protocol^=http]/best[ext=mp4]/best"
            )
            full_opts = {
                "format": full_fmt,
                "outtmpl": full_tmp_tpl,
                "merge_output_format": "mp4",
                "hls_prefer_native": True,
                "retries": 3,
                "fragment_retries": 3,
                "quiet": True,
                "no_warnings": True,
                "overwrites": True,
            }
            full_opts.update(self._ydl_common_opts())
            with yt_dlp.YoutubeDL(full_opts) as ydl:
                ydl.download([canonical_url])

            downloaded_full = next(
                (p for p in sorted(self.cache_dir.glob(f"podcast_full_{job_id}.*")) if p.is_file() and p.stat().st_size > 10000),
                None,
            )
            if downloaded_full:
                try:
                    trim_cmd = [
                        "ffmpeg", "-y",
                        "-ss", f"{s_t:.3f}",
                        "-i", str(downloaded_full),
                        "-t", f"{dur:.3f}",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                        "-pix_fmt", "yuv420p",
                    ]
                    if with_audio:
                        trim_cmd.extend(["-c:a", "aac", "-b:a", "192k"])
                    else:
                        trim_cmd.append("-an")
                    trim_cmd.extend(["-movflags", "+faststart", str(raw_seg)])
                    subprocess.run(trim_cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                finally:
                    for leftover in self.cache_dir.glob(f"podcast_full_{job_id}.*"):
                        try:
                            leftover.unlink()
                        except Exception:
                            pass

            if raw_seg.exists() and raw_seg.stat().st_size > 10000:
                return str(raw_seg)
        except Exception as e:
            db.log("WARNING", "PodcastExtractor", f"Segment download warning for job #{job_id}: {e}")
        return None

    def extract_audio_segment(
        self,
        url: str,
        start_sec: float,
        end_sec: float,
        job_id: int
    ) -> Optional[str]:
        """Extracts original podcast speakers' audio for the chosen clip window as MP3."""
        from config import AUDIO_DIR
        out_mp3 = AUDIO_DIR / f"podcast_orig_{job_id}.mp3"
        raw_seg = self.download_raw_segment(url, start_sec, end_sec, job_id=int(f"77{job_id}"), with_audio=True)
        if not raw_seg:
            return None
        try:
            cmd = [
                "ffmpeg", "-y",
                "-i", raw_seg,
                "-vn", "-acodec", "libmp3lame", "-b:a", "192k",
                str(out_mp3)
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if res.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 2048:
                return str(out_mp3)
        except Exception as e:
            db.log("WARNING", "PodcastExtractor", f"Original audio extraction failed for job #{job_id}: {e}")
        finally:
            try:
                if raw_seg and os.path.exists(raw_seg):
                    os.remove(raw_seg)
            except Exception:
                pass
        return None

    def download_av_clip(
        self,
        url: str,
        start_sec: float,
        end_sec: float,
        job_id: int
    ) -> Tuple[Optional[str], Optional[str], float]:
        """
        Downloads the exact [start_sec, end_sec] podcast clip ONCE with both video and original audio,
        then extracts the original audio MP3 from that same file so A/V lip-sync is 100% locked.
        Returns: (raw_mp4_path, orig_mp3_path, duration_sec)
        """
        from config import AUDIO_DIR
        raw_mp4 = self.download_raw_segment(url, start_sec, end_sec, job_id=job_id, with_audio=True)
        if not raw_mp4 or not os.path.exists(raw_mp4):
            return None, None, 0.0

        out_mp3 = AUDIO_DIR / f"podcast_orig_{job_id}.mp3"
        try:
            cmd = [
                "ffmpeg", "-y",
                "-i", raw_mp4,
                "-vn", "-acodec", "libmp3lame", "-b:a", "192k",
                str(out_mp3)
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if res.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 2048:
                probe = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(out_mp3)],
                    capture_output=True, text=True
                )
                dur = float(probe.stdout.strip()) if probe.returncode == 0 and probe.stdout.strip() else max(15.0, end_sec - start_sec)
                return raw_mp4, str(out_mp3), dur
        except Exception as e:
            db.log("WARNING", "PodcastExtractor", f"Original audio split failed for job #{job_id}: {e}")
        return raw_mp4, None, 0.0

    @staticmethod
    def build_word_timings_from_segments(
        segments: List[Dict[str, Any]],
        start_sec: float,
        end_sec: float,
        total_duration: float
    ) -> List[Dict[str, Any]]:
        """
        Slices podcast transcript segments for [start_sec, end_sec] into re-zeroed word timings.
        Uses exact YouTube json3 word-level timestamps when available and strips words before start_sec.
        """
        window_segs = [
            s for s in (segments or [])
            if s["end"] >= start_sec and s["start"] <= end_sec and s.get("text", "").strip()
        ]
        word_timings: List[Dict[str, Any]] = []
        noise_tokens = {"[music]", "[applause]", "[laughter]", ">>"}

        for s in window_segs:
            if s.get("words"):
                for w_obj in s["words"]:
                    tok = w_obj["word"].strip()
                    if not tok or tok.lower() in noise_tokens:
                        continue
                    # Skip words spoken BEFORE this clip window started (fixes t=0:00 pile-up)
                    if float(w_obj["end"]) <= start_sec + 0.05 or float(w_obj["start"]) < start_sec - 0.10:
                        continue
                    rs = round(max(0.0, float(w_obj["start"]) - start_sec), 3)
                    re_t = round(min(total_duration, max(rs + 0.08, float(w_obj["end"]) - start_sec)), 3)
                    if rs < total_duration:
                        word_timings.append({"word": tok, "start": rs, "end": re_t})
                continue

            seg_start = float(s["start"])
            seg_end = float(s["end"])
            words = [w for w in s["text"].split() if w.lower() not in noise_tokens]
            if not words:
                continue

            # If segment started before start_sec, trim proportional leading words
            if seg_start < start_sec and seg_end > start_sec:
                skip_frac = min(0.95, (start_sec - seg_start) / max(0.2, seg_end - seg_start))
                drop_n = int(len(words) * skip_frac)
                words = words[drop_n:]
                seg_start = start_sec
            if not words:
                continue

            rel_start = max(0.0, seg_start - start_sec)
            rel_end = min(total_duration, max(rel_start + 0.25, seg_end - start_sec))
            total_chars = sum(max(1, len(w)) for w in words)
            cur_t = rel_start
            seg_dur = max(0.25, rel_end - rel_start)
            for w in words:
                w_dur = seg_dur * (max(1, len(w)) / total_chars)
                word_timings.append({
                    "word": w,
                    "start": round(cur_t, 3),
                    "end": round(cur_t + w_dur, 3)
                })
                cur_t += w_dur

        # Ensure strictly non-overlapping monotonic word timings so ASS never stacks 2 lines
        word_timings.sort(key=lambda x: x["start"])
        for idx in range(len(word_timings) - 1):
            nxt_s = word_timings[idx + 1]["start"]
            if word_timings[idx]["end"] > nxt_s:
                word_timings[idx]["end"] = round(max(word_timings[idx]["start"] + 0.05, nxt_s), 3)
                if word_timings[idx + 1]["start"] < word_timings[idx]["end"]:
                    word_timings[idx + 1]["start"] = word_timings[idx]["end"]
        return word_timings

    def build_podcast_persons_background(
        self,
        url: str,
        start_sec: float,
        end_sec: float,
        job_id: int,
        visual_style: str = "split_cyber_pip",
        target_duration: Optional[float] = None,
        cyber_bg_path: Optional[str] = None,
        border_rgb: Tuple[int, int, int] = (0, 229, 255),
        pre_downloaded_raw: Optional[str] = None,
        preserve_sync: bool = True,
        persons: Optional[List[str]] = None
    ) -> Optional[str]:
        """
        Composes a 1080x1920 vertical background featuring the actual podcast persons/speakers.
        When `pre_downloaded_raw` & `preserve_sync=True` are used, never loops from frame 0 so
        speakers' mouths stay 100% locked to the original podcast voice!
        """
        owns_raw = False
        raw_seg = pre_downloaded_raw if (pre_downloaded_raw and os.path.exists(pre_downloaded_raw)) else None
        if not raw_seg:
            raw_seg = self.download_raw_segment(url, start_sec, end_sec, job_id=job_id, with_audio=False)
            owns_raw = True
        if not raw_seg:
            return None

        dur = max(12.0, float(target_duration or (end_sec - start_sec) or 45.0))
        out_bg = self.cache_dir / f"podcast_styled_bg_{job_id}.mp4"
        hex_border = "0x{:02X}{:02X}{:02X}".format(*border_rgb[:3])
        in_flags = ["-i", raw_seg] if preserve_sync else ["-stream_loop", "-1", "-i", raw_seg]
        sync_pad = ",tpad=stop_mode=clone:stop_duration=3" if preserve_sync else ""

        try:
            style_norm = (visual_style or "split_cyber_pip").lower().strip()

            if style_norm in ("split_cyber_pip", "floating_pip_3d") and cyber_bg_path and os.path.exists(cyber_bg_path):
                if style_norm == "split_cyber_pip":
                    fc = (
                        f"[1:v]scale=1000:562:force_original_aspect_ratio=increase,"
                        f"crop=1000:562{sync_pad},pad=1008:570:4:4:color={hex_border}[cam];"
                        f"[0:v][cam]overlay=36:215:shortest=1[outv]"
                    )
                else:
                    fc = (
                        f"[1:v]scale=460:260:force_original_aspect_ratio=increase,"
                        f"crop=460:260{sync_pad},pad=468:268:4:4:color={hex_border}[cam];"
                        f"[0:v][cam]overlay=574:225:shortest=1[outv]"
                    )
                cmd = [
                    "ffmpeg", "-y",
                    "-i", cyber_bg_path,
                    *in_flags,
                    "-t", f"{dur:.2f}",
                    "-filter_complex", fc,
                    "-map", "[outv]",
                    "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    str(out_bg)
                ]
            elif style_norm == "dual_speaker_stack":
                fc = (
                    f"color=c=0x050811:s=1080x1920:r=24:d={dur:.2f}[base];"
                    f"[0:v]split=2[left_raw][right_raw];"
                    f"[left_raw]crop=iw/2:ih:0:0,scale=1000:680:force_original_aspect_ratio=increase,crop=1000:680{sync_pad},"
                    f"pad=1006:686:3:3:color={hex_border}[top_cam];"
                    f"[right_raw]crop=iw/2:ih:iw/2:0,scale=1000:680:force_original_aspect_ratio=increase,crop=1000:680{sync_pad},"
                    f"pad=1006:686:3:3:color={hex_border}[bot_cam];"
                    f"[base][top_cam]overlay=37:210[s1];"
                    f"[s1][bot_cam]overlay=37:940[outv]"
                )
                cmd = [
                    "ffmpeg", "-y",
                    *in_flags,
                    "-t", f"{dur:.2f}",
                    "-filter_complex", fc,
                    "-map", "[outv]",
                    "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    str(out_bg)
                ]
            elif style_norm == "cinema_blur_fill":
                fc = (
                    f"[0:v]split=2[bg_src][fg_src];"
                    f"[bg_src]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920{sync_pad},"
                    f"boxblur=24:4,eq=brightness=-0.22[bg];"
                    f"[fg_src]scale=1020:574:force_original_aspect_ratio=decrease{sync_pad},"
                    f"pad=1028:582:(1028-iw)/2:(582-ih)/2:color={hex_border}[fg];"
                    f"[bg][fg]overlay=26:580[outv]"
                )
                cmd = [
                    "ffmpeg", "-y",
                    *in_flags,
                    "-t", f"{dur:.2f}",
                    "-filter_complex", fc,
                    "-map", "[outv]",
                    "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    str(out_bg)
                ]
            elif style_norm == "noir_podcast":
                from modules.speaker_tracker import speaker_tracker
                track = speaker_tracker.track_speaker_crop_timeline(raw_seg, persons=persons)
                vf = f"{track['crop_filter']},hue=s=0,eq=contrast=1.22:brightness=-0.10{sync_pad},fps=24"
                cmd = [
                    "ffmpeg", "-y",
                    *in_flags,
                    "-t", f"{dur:.2f}",
                    "-vf", vf,
                    "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    str(out_bg)
                ]
            else:
                from modules.speaker_tracker import speaker_tracker
                track = speaker_tracker.track_speaker_crop_timeline(raw_seg, persons=persons)
                vf = f"{track['crop_filter']},eq=brightness=-0.10:contrast=1.08:saturation=1.1{sync_pad},fps=24"
                cmd = [
                    "ffmpeg", "-y",
                    *in_flags,
                    "-t", f"{dur:.2f}",
                    "-vf", vf,
                    "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    str(out_bg)
                ]

            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if res.returncode == 0 and out_bg.exists():
                return str(out_bg)
        except Exception as e:
            db.log("WARNING", "PodcastExtractor", f"Podcast persons layout '{visual_style}' fallback to Cyber 3D for job #{job_id}: {e}")
        finally:
            if owns_raw:
                try:
                    if raw_seg and os.path.exists(raw_seg):
                        os.remove(raw_seg)
                except Exception:
                    pass
        return None

    def download_video_segment(
        self,
        url: str,
        start_sec: float,
        end_sec: float,
        job_id: int,
        target_duration: Optional[float] = None
    ) -> Optional[str]:
        """Backward-compatible wrapper returning a 9:16 podcast clip backdrop."""
        return self.build_podcast_persons_background(
            url=url,
            start_sec=start_sec,
            end_sec=end_sec,
            job_id=job_id,
            visual_style="podcast_clip",
            target_duration=target_duration
        )


podcast_extractor = PodcastExtractor()
