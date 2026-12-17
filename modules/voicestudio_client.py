import atexit
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
import config
from modules.database import db


def edge_rate_to_speed(rate_str: Optional[str]) -> float:
    """Converts EdgeTTS rate strings like '+14%' or '-5%' into VoiceStudio speed multipliers (0.5..2.0)."""
    if not rate_str:
        return 1.0
    s = str(rate_str).strip()
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)%", s)
    if m:
        val = 1.0 + (float(m.group(1)) / 100.0)
        return round(max(0.5, min(2.0, val)), 3)
    try:
        val = float(s)
        return round(max(0.5, min(2.0, val)), 3)
    except ValueError:
        return 1.0


def tone_to_instructions(tone: Dict[str, Any], is_hindi: bool = False) -> str:
    """Maps expressive beat tone metadata into concise natural delivery guidance for VoiceStudio engines."""
    label = (tone.get("label") or "").lower()
    if "hook" in label:
        base = "Punchy, authoritative, energetic opening hook with clear articulation."
    elif "reaction" in label:
        base = "Conversational, intrigued reaction tone with natural vocal inflection."
    elif "reveal" in label:
        base = "Dramatic, lower-chest emphasis for a key reveal or plot twist."
    elif "warning" in label:
        base = "Serious, high-stakes cautionary tone."
    elif "stat" in label:
        base = "Measured, deliberate emphasis on key numbers and facts."
    elif "outro" in label:
        base = "Confident, decisive closing sign-off."
    else:
        base = "Clear, engaging documentary storyteller cadence."
    if is_hindi:
        return f"{base} Speak naturally in conversational Hindi with crisp English technical terms and numbers."
    return base


class VoiceStudioClient:
    """
    HTTP client bridging CyberShorts AI Video Automation with local/remote VoiceStudio
    (https://github.com/debpalash/VoiceStudio) via its OpenAI-compatible & native REST APIs.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        voice: Optional[str] = None,
        hindi_voice: Optional[str] = None,
        timeout_sec: Optional[int] = None,
    ):
        self._base_url_override = base_url
        self._api_key_override = api_key
        self._model_override = model
        self._voice_override = voice
        self._hindi_voice_override = hindi_voice
        self._timeout_override = timeout_sec
        self._meta_lock = threading.Lock()
        self._voice_lock_guard = threading.Lock()
        self._meta_cache: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}
        self._profile_cache: Dict[str, Dict[str, Any]] = {}
        self._meta_cache_ttl = 15.0

    @property
    def base_url(self) -> str:
        raw = self._base_url_override or os.getenv("VOICESTUDIO_URL") or getattr(config, "VOICESTUDIO_URL", "http://127.0.0.1:3900")
        return str(raw).strip().rstrip("/")

    @property
    def api_key(self) -> str:
        raw = self._api_key_override if self._api_key_override is not None else (os.getenv("VOICESTUDIO_API_KEY") or getattr(config, "VOICESTUDIO_API_KEY", ""))
        return str(raw or "").strip()

    @property
    def model(self) -> str:
        raw = self._model_override or os.getenv("VOICESTUDIO_MODEL") or getattr(config, "VOICESTUDIO_MODEL", "omnivoice")
        return str(raw or "omnivoice").strip()

    @property
    def voice(self) -> str:
        raw = self._voice_override or os.getenv("VOICESTUDIO_VOICE") or getattr(config, "VOICESTUDIO_VOICE", "default")
        return str(raw or "default").strip()

    @property
    def hindi_voice(self) -> str:
        raw = self._hindi_voice_override or os.getenv("VOICESTUDIO_HINDI_VOICE") or getattr(config, "VOICESTUDIO_HINDI_VOICE", "")
        return str(raw).strip() or self.voice

    @property
    def timeout_sec(self) -> int:
        raw = self._timeout_override or os.getenv("VOICESTUDIO_TIMEOUT_SEC") or getattr(config, "VOICESTUDIO_TIMEOUT_SEC", 120)
        return max(10, int(raw))

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        key = self.api_key
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def _has_cached_gguf_pair(cache_dir: Optional[str]) -> bool:
        """Detects downloaded Serveurperso/OmniVoice-GGUF base+tokenizer weight pairs in the HF cache."""
        candidates = [
            cache_dir,
            os.getenv("OMNIVOICE_CACHE_DIR"),
            os.getenv("HF_HUB_CACHE"),
        ]
        for raw_root in candidates:
            if not raw_root:
                continue
            snaps_dir = Path(str(raw_root)) / "models--Serveurperso--OmniVoice-GGUF" / "snapshots"
            if not snaps_dir.is_dir():
                continue
            for snap in snaps_dir.iterdir():
                if not snap.is_dir():
                    continue
                bases = [p for p in snap.glob("omnivoice-base-*.gguf") if p.is_file() and p.stat().st_size > 1_000_000]
                toks = [p for p in snap.glob("omnivoice-tokenizer-*.gguf") if p.is_file() and p.stat().st_size > 1_000_000]
                if bases and toks:
                    return True
        return False

    @staticmethod
    def _model_license_issues(model: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Returns unaccepted required licenses (own entry + any license_dependencies)."""
        missing: List[Dict[str, Any]] = []
        rid = str(model.get("repo_id") or model.get("hf_repo") or "").strip()
        own = model.get("license_acceptance")
        if isinstance(own, dict) and own.get("required") and own.get("accepted") is not True:
            missing.append({
                "repo_id": str(own.get("repo_id") or rid),
                "license": str(own.get("license") or (model.get("license_info") or {}).get("license") or ""),
                "fingerprint": own.get("fingerprint"),
            })
        seen = {item["repo_id"] for item in missing if item.get("repo_id")}
        for dep in model.get("license_dependencies") or []:
            if not isinstance(dep, dict):
                continue
            dep_id = str(dep.get("repo_id") or "").strip()
            if not dep_id or dep_id in seen:
                continue
            if dep.get("required") and dep.get("accepted") is not True:
                seen.add(dep_id)
                missing.append({
                    "repo_id": dep_id,
                    "license": str(dep.get("license") or ""),
                    "fingerprint": dep.get("fingerprint"),
                })
        return missing

    def probe_status(self, timeout: float = 2.0, force_refresh: bool = False) -> Dict[str, Any]:
        """Discovers live VoiceStudio server health, device, active engine, and voices without downloading models."""
        url = self.base_url
        target_id = self.model.lower()
        cache_key = (url, target_id)
        out: Dict[str, Any] = {
            "url": url,
            "provider": os.getenv("VOICE_PROVIDER") or getattr(config, "VOICE_PROVIDER", "auto"),
            "configured_model": self.model,
            "configured_voice": self.voice,
            "configured_hindi_voice": self.hindi_voice,
            "reachable": False,
            "healthy": False,
            "ready_to_speak": False,
            "status": "offline",
            "device": None,
            "engine": None,
            "active_model": None,
            "installed_models": [],
            "version": None,
            "voices": [],
            "profiles": [],
            "engines": [],
            "profile_locked": False,
            "error": None,
        }
        try:
            r = requests.get(f"{url}/health", headers=self._headers(), timeout=(min(0.4, timeout), timeout))
            out["reachable"] = True
            if r.status_code == 200:
                h = r.json()
                out["healthy"] = h.get("status") == "ok"
                out["status"] = h.get("status", "ok")
                out["device"] = h.get("device")
                out["engine"] = h.get("engine")
                out["version"] = h.get("version")
            elif r.status_code == 503:
                h = r.json()
                out["status"] = h.get("status", "starting")
                out["error"] = h.get("label") or "VoiceStudio is starting up"
                with self._meta_lock:
                    self._meta_cache.pop(cache_key, None)
                return out
            else:
                out["status"] = f"http_{r.status_code}"
                out["error"] = f"/health returned HTTP {r.status_code}"
                with self._meta_lock:
                    self._meta_cache.pop(cache_key, None)
                return out
        except Exception as exc:
            out["error"] = str(exc)
            with self._meta_lock:
                self._meta_cache.pop(cache_key, None)
            return out

        if not out["healthy"]:
            with self._meta_lock:
                self._meta_cache.pop(cache_key, None)
            return out

        # Serve cached engine/voice discovery briefly so frequent UI polling never blocks
        cached_meta: Optional[Dict[str, Any]] = None
        if not force_refresh:
            now = time.monotonic()
            with self._meta_lock:
                entry = self._meta_cache.get(cache_key)
                if entry and (now - entry[0]) < self._meta_cache_ttl:
                    cached_meta = entry[1]

        ready_flag: Optional[bool] = None
        if cached_meta is not None:
            out["active_model"] = cached_meta.get("active_model")
            out["installed_models"] = list(cached_meta.get("installed_models") or [])
            out["engine"] = cached_meta.get("engine") or out["engine"]
            out["engines"] = list(cached_meta.get("engines") or [])
            out["voices"] = list(cached_meta.get("voices") or [])
            out["profiles"] = list(cached_meta.get("profiles") or [])
            out["profile_locked"] = bool(cached_meta.get("profile_locked"))
            out["error"] = cached_meta.get("error") or out["error"]
            ready_flag = cached_meta.get("ready_to_speak")
        else:
            fast_timeout = (min(1.0, max(float(timeout), 0.4)), max(float(timeout), 5.0))
            used_fast_models = False
            got_meta = False

            # Fast VoiceStudio native path: /models (<500ms, reflects actual downloaded weights) + /profiles (<50ms)
            try:
                mr = requests.get(f"{url}/models", headers=self._headers(), timeout=fast_timeout)
                if mr.status_code == 200:
                    raw_models = mr.json()
                    models_payload = raw_models.get("models") if isinstance(raw_models, dict) else raw_models
                    if isinstance(models_payload, list):
                        used_fast_models = True
                        got_meta = True
                        tts_models = [
                            m for m in models_payload
                            if isinstance(m, dict)
                            and (
                                str(m.get("role") or "").upper() == "TTS"
                                or "tts" in [str(f).lower() for f in (m.get("families") or [])]
                            )
                        ]
                        installed_tts = [m for m in tts_models if m.get("installed") is True]
                        licensed_installed_tts = [
                            m for m in installed_tts
                            if not self._model_license_issues(m)
                        ]
                        installed_ids = {
                            str(e).lower()
                            for m in licensed_installed_tts
                            for e in (m.get("engines") or [])
                        }
                        all_catalog_engines = sorted({
                            str(e).lower()
                            for m in tts_models
                            for e in (m.get("engines") or [])
                        })
                        out["installed_models"] = [
                            str(m.get("hf_repo") or m.get("repo_id") or m.get("label") or "")
                            for m in installed_tts
                        ]

                        # Also detect Serveurperso/OmniVoice-GGUF (quant_map engine outside /models catalog)
                        cache_dir_hint = raw_models.get("hf_cache_dir") if isinstance(raw_models, dict) else None
                        gguf_cached = self._has_cached_gguf_pair(cache_dir_hint)
                        gguf_licensed = False
                        if gguf_cached:
                            if "Serveurperso/OmniVoice-GGUF" not in out["installed_models"]:
                                out["installed_models"].append("Serveurperso/OmniVoice-GGUF")
                            try:
                                lr = requests.get(
                                    f"{url}/models/licenses/acceptance/Serveurperso/OmniVoice-GGUF",
                                    headers=self._headers(),
                                    timeout=fast_timeout,
                                )
                                if lr.status_code == 200:
                                    lp = lr.json()
                                    gguf_licensed = bool(lp.get("accepted")) or not bool(lp.get("required", True))
                                elif lr.status_code == 404:
                                    gguf_licensed = True
                            except Exception:
                                gguf_licensed = False
                            if gguf_licensed:
                                installed_ids.add("omnivoice-gguf")

                        if gguf_cached or "omnivoice-gguf" in all_catalog_engines:
                            all_catalog_engines = sorted(set(all_catalog_engines) | {"omnivoice-gguf"})

                        out["engines"] = [
                            (
                                {
                                    "id": eid,
                                    "available": eid in installed_ids or (eid == "omnivoice-gguf" and gguf_cached),
                                    "license_required": True,
                                    "license_accepted": gguf_licensed,
                                }
                                if eid == "omnivoice-gguf" and gguf_cached
                                else {"id": eid, "available": eid in installed_ids}
                            )
                            for eid in all_catalog_engines
                        ]
                        if gguf_licensed and (target_id == "omnivoice-gguf" or not licensed_installed_tts):
                            out["active_model"] = "Serveurperso/OmniVoice-GGUF"
                            out["engine"] = "omnivoice-gguf"
                        elif licensed_installed_tts:
                            matched = [
                                m for m in licensed_installed_tts
                                if target_id in [str(e).lower() for e in (m.get("engines") or [])]
                            ]
                            chosen = matched[0] if matched else licensed_installed_tts[0]
                            out["active_model"] = chosen.get("hf_repo") or chosen.get("repo_id")
                            if not out["engine"] and chosen.get("engines"):
                                out["engine"] = chosen["engines"][0]
                        elif installed_tts and not out["error"]:
                            issues = self._model_license_issues(installed_tts[0])
                            need_names = ", ".join(x["repo_id"] for x in issues if x.get("repo_id"))
                            unlicensed_repo = need_names or installed_tts[0].get("repo_id") or installed_tts[0].get("hf_repo") or "installed TTS model"
                            out["error"] = f"Licence acceptance required in VoiceStudio Model Manager for {unlicensed_repo}."
                        elif gguf_cached and not gguf_licensed and not out["error"]:
                            out["error"] = (
                                "Licence acceptance required in VoiceStudio (http://127.0.0.1:3900/) "
                                "for Serveurperso/OmniVoice-GGUF."
                            )

                        ready_flag = bool(
                            installed_ids and (
                                target_id in installed_ids
                                or target_id in ("tts-1", "tts-1-hd", "gpt-4o-mini-tts")
                                or bool(installed_ids)
                            )
                        )
            except Exception:
                pass

            if used_fast_models:
                try:
                    pr = requests.get(f"{url}/profiles", headers=self._headers(), timeout=fast_timeout)
                    if pr.status_code == 200:
                        prof_list = pr.json()
                        if isinstance(prof_list, list):
                            profiles = []
                            target_v = self.voice.strip().lower()
                            target_locked = False
                            for p in prof_list:
                                if not isinstance(p, dict) or not p.get("id"):
                                    continue
                                pid = str(p.get("id"))
                                p_locked = bool(p.get("is_locked") or p.get("locked_audio_path"))
                                p_has_ref = bool(p_locked or p.get("ref_audio_path") or str(p.get("kind") or "").lower() == "clone")
                                p_meta = {
                                    "voice_id": pid,
                                    "id": pid,
                                    "name": p.get("name"),
                                    "type": "profile",
                                    "language": p.get("language"),
                                    "kind": p.get("kind") or "design",
                                    "seed": p.get("seed"),
                                    "is_locked": p_locked,
                                    "has_ref": p_has_ref,
                                }
                                profiles.append(p_meta)
                                with self._meta_lock:
                                    self._profile_cache[pid] = p_meta
                                if pid.lower() == target_v or str(p.get("name") or "").strip().lower() == target_v:
                                    target_locked = p_has_ref
                            out["profile_locked"] = target_locked
                            aliases = [
                                {"voice_id": name, "id": name, "name": name.capitalize(), "type": "openai_alias"}
                                for name in (
                                    "alloy", "ash", "ballad", "cedar", "coral", "echo",
                                    "fable", "marin", "nova", "onyx", "sage", "shimmer", "verse",
                                )
                            ]
                            out["profiles"] = profiles
                            out["voices"] = aliases + profiles
                except Exception:
                    pass
            else:
                # Fallback for mock HTTP servers or non-catalog OpenAI-compat TTS endpoints
                meta_timeout = (min(1.0, max(float(timeout), 0.4)), max(float(timeout), 30.0))
                try:
                    er = requests.get(f"{url}/engines/tts", headers=self._headers(), timeout=meta_timeout)
                    if er.status_code == 200:
                        ep = er.json()
                        out["active_model"] = ep.get("active_model")
                        out["engine"] = ep.get("active") or out["engine"]
                        out["engines"] = ep.get("backends") or []
                        got_meta = True
                except Exception:
                    pass

                try:
                    vr = requests.get(f"{url}/v1/audio/voices", headers=self._headers(), timeout=meta_timeout)
                    if vr.status_code == 200:
                        vp = vr.json()
                        voices = vp.get("voices") or []
                        out["voices"] = voices
                        out["profiles"] = [v for v in voices if v.get("type") == "profile"]
                        if not out["engines"] and vp.get("engines"):
                            out["engines"] = vp["engines"]
                        got_meta = True
                except Exception:
                    pass

            if ready_flag is None:
                matching_engine_available = False
                any_engine_available = False
                for eng in out["engines"]:
                    if not isinstance(eng, dict):
                        continue
                    eid = str(eng.get("id") or "").lower()
                    avail = bool(eng.get("available"))
                    if avail:
                        any_engine_available = True
                        if eid == target_id or target_id in ("tts-1", "tts-1-hd", "gpt-4o-mini-tts"):
                            matching_engine_available = True
                ready_flag = bool(
                    out["healthy"] and (out["active_model"] or matching_engine_available or any_engine_available)
                )

            if got_meta:
                with self._meta_lock:
                    self._meta_cache[cache_key] = (
                        time.monotonic(),
                        {
                            "active_model": out["active_model"],
                            "installed_models": list(out["installed_models"]),
                            "engine": out["engine"],
                            "engines": list(out["engines"]),
                            "voices": list(out["voices"]),
                            "profiles": list(out["profiles"]),
                            "profile_locked": bool(out["profile_locked"]),
                            "error": out["error"],
                            "ready_to_speak": ready_flag,
                        },
                    )

        out["ready_to_speak"] = bool(ready_flag)
        return out

    def list_tts_models(self, timeout: float = 8.0) -> Dict[str, Any]:
        """Fetches VoiceStudio TTS catalog, license status, and live install progress for remote dashboard UI."""
        url = self.base_url
        try:
            mr = requests.get(f"{url}/models", headers=self._headers(), timeout=timeout)
            if mr.status_code != 200:
                return {"ok": False, "error": f"/models returned HTTP {mr.status_code}", "models": []}
            raw = mr.json()
            items = raw.get("models") if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                items = []
        except Exception as exc:
            return {"ok": False, "error": str(exc), "models": []}

        install_jobs: Dict[str, Any] = {}
        try:
            sr = requests.get(f"{url}/models/install/status", headers=self._headers(), timeout=timeout)
            if sr.status_code == 200:
                sp = sr.json()
                for job in sp.get("jobs") or []:
                    if isinstance(job, dict) and job.get("repo_id"):
                        install_jobs[str(job["repo_id"])] = job
        except Exception:
            pass

        avail_engines: set[str] = set()
        try:
            er = requests.get(f"{url}/engines/tts", headers=self._headers(), timeout=min(timeout, 2.5))
            if er.status_code == 200:
                ep = er.json()
                for b in ep.get("backends") or []:
                    if isinstance(b, dict) and b.get("available") and b.get("id"):
                        avail_engines.add(str(b["id"]).strip().lower())
        except Exception:
            pass

        tts_rows = []
        for m in items:
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or "").upper()
            families = [str(f).lower() for f in (m.get("families") or [])]
            if role != "TTS" and "tts" not in families:
                continue
            rid = str(m.get("repo_id") or m.get("hf_repo") or "")
            lic_info = m.get("license_info") or {}
            lic_acc = m.get("license_acceptance") or {}
            raw_deps = [d for d in (m.get("license_dependencies") or []) if isinstance(d, dict)]
            missing_lics = self._model_license_issues(m)
            dep_required = any(bool(d.get("required")) for d in raw_deps)
            dep_accepted = all(bool(d.get("accepted")) for d in raw_deps if d.get("required"))
            own_required = bool(lic_acc.get("required"))
            own_accepted = bool(lic_acc.get("accepted")) if own_required else True
            lic_parts = [str(lic_info.get("license") or "").strip()]
            for d in raw_deps:
                if d.get("required"):
                    d_lic = str(d.get("license") or "").strip()
                    d_tag = f"{d.get('repo_id')} ({d_lic})" if d_lic else str(d.get("repo_id") or "")
                    if d_tag and d_tag not in lic_parts:
                        lic_parts.append(d_tag)
            engines_list = [str(e) for e in (m.get("engines") or [])]
            tts_rows.append({
                "repo_id": rid,
                "hf_repo": str(m.get("hf_repo") or rid),
                "label": str(m.get("label") or rid),
                "engines": engines_list,
                "engine_available": True if not avail_engines else any(e.lower() in avail_engines for e in engines_list),
                "size_gb": m.get("size_gb"),
                "installed": bool(m.get("installed")),
                "incomplete": bool(m.get("incomplete")),
                "curated": bool(m.get("curated")),
                "supported": bool(m.get("supported", True)),
                "note": str(m.get("note") or ""),
                "license": " + ".join(p for p in lic_parts if p),
                "commercial_use": lic_info.get("commercial_use"),
                "license_required": own_required or dep_required,
                "license_accepted": own_accepted and dep_accepted and not missing_lics,
                "license_dependencies": [
                    {
                        "repo_id": str(d.get("repo_id") or ""),
                        "license": str(d.get("license") or ""),
                        "required": bool(d.get("required")),
                        "accepted": bool(d.get("accepted")),
                    }
                    for d in raw_deps if d.get("repo_id")
                ],
                "missing_licenses": [x["repo_id"] for x in missing_lics if x.get("repo_id")],
                "install_job": install_jobs.get(rid),
            })

        return {
            "ok": True,
            "disk_free_gb": raw.get("disk_free_gb") if isinstance(raw, dict) else None,
            "models": tts_rows,
            "active_jobs": list(install_jobs.values()),
        }

    def install_model(
        self,
        repo_id: str,
        accept_license: bool = False,
        engine: Optional[str] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        """Optionally records explicit license confirmation (own + dependency repos) and triggers /models/install."""
        url = self.base_url
        rid = str(repo_id or "").strip()
        if not rid:
            return {"started": False, "error": "repo_id is required."}

        catalog = self.list_tts_models(timeout=timeout)
        match = next((m for m in catalog.get("models", []) if m.get("repo_id") == rid), None)
        dep_ids: List[str] = []
        if match:
            for d in match.get("license_dependencies") or []:
                did = str(d.get("repo_id") or "").strip()
                if did and did != rid and did not in dep_ids:
                    dep_ids.append(did)

        # 1. Respect license gate explicitly for both primary repo and any gated dependency repos
        repos_to_check = [rid] + dep_ids
        pending_accepts: List[Dict[str, Any]] = []
        try:
            for check_id in repos_to_check:
                lr = requests.get(f"{url}/models/licenses/acceptance/{check_id}", headers=self._headers(), timeout=timeout)
                if lr.status_code == 200:
                    lp = lr.json()
                    if lp.get("required") and not lp.get("accepted"):
                        pending_accepts.append({
                            "repo_id": check_id,
                            "license": str(lp.get("license") or ""),
                            "fingerprint": lp.get("fingerprint"),
                        })
            if pending_accepts:
                if not accept_license:
                    lic_summary = ", ".join(
                        f"{p['repo_id']} ({p['license']})" if p["license"] else p["repo_id"]
                        for p in pending_accepts
                    )
                    return {
                        "started": False,
                        "license_required": True,
                        "repo_id": rid,
                        "license": lic_summary,
                        "missing_licenses": [p["repo_id"] for p in pending_accepts],
                        "error": f"Explicit confirmation required to accept license terms for {lic_summary}.",
                    }
                for p in pending_accepts:
                    ar = requests.post(
                        f"{url}/models/licenses/accept",
                        headers=self._headers({"Content-Type": "application/json"}),
                        json={"repo_id": p["repo_id"], "fingerprint": p.get("fingerprint"), "accepted": True},
                        timeout=timeout,
                    )
                    if ar.status_code != 200:
                        return {"started": False, "error": f"License acceptance failed for {p['repo_id']} ({ar.status_code}): {ar.text[:250]}"}
        except Exception as exc:
            return {"started": False, "error": f"License check failed: {exc}"}

        # 2. Check if already installed (just select engine + refresh cache)
        if match and match.get("installed"):
            with self._meta_lock:
                self._meta_cache.clear()
            selected_engine = engine or (match.get("engines") or [None])[0]
            if selected_engine:
                try:
                    requests.post(
                        f"{url}/engines/select",
                        headers=self._headers({"Content-Type": "application/json"}),
                        json={"family": "tts", "backend_id": selected_engine},
                        timeout=timeout,
                    )
                except Exception:
                    pass
            return {"started": False, "already_installed": True, "repo_id": rid, "engine": selected_engine}

        # 3. Trigger VoiceStudio download worker
        ir = requests.post(
            f"{url}/models/install",
            headers=self._headers({"Content-Type": "application/json"}),
            json={"repo_id": rid, "target": "local"},
            timeout=timeout,
        )
        with self._meta_lock:
            self._meta_cache.clear()
        if ir.status_code not in (200, 202):
            detail = ir.text[:300]
            try:
                detail = ir.json().get("detail") or detail
            except Exception:
                pass
            return {"started": False, "error": f"Install returned HTTP {ir.status_code}: {detail}"}

        payload = ir.json() if ir.headers.get("Content-Type", "").startswith("application/json") else {}
        return {
            "started": True,
            "repo_id": rid,
            "engine": engine or (match.get("engines") or [None])[0] if match else engine,
            "response": payload,
        }

    def get_profile_info(self, voice_ref: Optional[str]) -> Dict[str, Any]:
        """Returns cached profile metadata (kind, is_locked, has_ref, seed) for consistent speaker seeding."""
        key = str(voice_ref or "").strip()
        if not key:
            return {}
        with self._meta_lock:
            if key in self._profile_cache:
                return dict(self._profile_cache[key])
            kl = key.lower()
            for item in self._profile_cache.values():
                if str(item.get("name") or "").strip().lower() == kl:
                    return dict(item)
        return {}

    def _lock_designed_profile(self, profile_id: str, seed: int = 42, timeout: Optional[float] = None) -> bool:
        """Generates one anchor sample and locks a Design profile so VoiceStudio clones the identical voice across all beats."""
        url = self.base_url
        req_timeout = max(float(timeout or 0.0), float(self.timeout_sec), 180.0)
        try:
            gen_resp = requests.post(
                f"{url}/generate",
                headers=self._headers(),
                data={
                    "text": "Security teams isolated the gateway node after the alert.",
                    "profile_id": profile_id,
                    "seed": str(seed),
                    "language": "English",
                },
                timeout=req_timeout,
            )
            if gen_resp.status_code != 200:
                return False
            history_id = (gen_resp.headers.get("X-Audio-Id") or "").strip()
            if not history_id:
                return False
            lock_resp = requests.post(
                f"{url}/profiles/{profile_id}/lock",
                headers=self._headers(),
                data={"history_id": history_id, "seed": str(seed)},
                timeout=min(req_timeout, 20.0),
            )
            if lock_resp.status_code != 200:
                return False
            with self._meta_lock:
                self._meta_cache.clear()
                cur = dict(self._profile_cache.get(profile_id) or {"id": profile_id})
                cur.update({"is_locked": True, "has_ref": True, "seed": int(seed)})
                self._profile_cache[profile_id] = cur
            db.log("INFO", "VoiceStudio", f"Locked voice profile {profile_id} (take={history_id}, seed={seed}) for identical voice across beats")
            return True
        except Exception:
            return False

    def ensure_designed_indian_profile(self, desired_voice: str, timeout: float = 10.0, lock_voice: bool = True) -> str:
        """Resolves, provisions, and locks 'Indian Male Narrator' so every beat uses the exact same speaker voice."""
        raw = (desired_voice or "").strip()
        aliases = {
            "", "default", "alloy", "ash", "ballad", "cedar", "coral", "echo",
            "fable", "marin", "nova", "onyx", "sage", "shimmer", "verse",
        }
        if raw.lower() in aliases:
            return raw or "default"

        url = self.base_url
        with self._voice_lock_guard:
            try:
                pr = requests.get(f"{url}/profiles", headers=self._headers(), timeout=timeout)
                if pr.status_code != 200:
                    return raw
                profiles = pr.json()
                if not isinstance(profiles, list):
                    return raw

                matched: Optional[Dict[str, Any]] = None
                for p in profiles:
                    if not isinstance(p, dict):
                        continue
                    pid = str(p.get("id") or "")
                    if not pid:
                        continue
                    p_locked = bool(p.get("is_locked") or p.get("locked_audio_path"))
                    p_has_ref = bool(p_locked or p.get("ref_audio_path") or str(p.get("kind") or "").lower() == "clone")
                    p_meta = {
                        "id": pid,
                        "name": p.get("name"),
                        "kind": p.get("kind") or "design",
                        "seed": p.get("seed"),
                        "is_locked": p_locked,
                        "has_ref": p_has_ref,
                    }
                    with self._meta_lock:
                        self._profile_cache[pid] = p_meta
                    if pid == raw or str(p.get("name") or "").strip().lower() == raw.lower():
                        matched = p_meta
                        break
                    if raw in ("fea88093", "Indian Male Narrator") and str(p.get("name") or "").strip().lower() == "indian male narrator":
                        matched = p_meta
                        break

                if matched is None and raw in ("fea88093", "Indian Male Narrator"):
                    vd = {
                        "Gender": "male",
                        "Age": "young adult",
                        "Pitch": "low pitch",
                        "Style": "Auto",
                        "EnglishAccent": "indian accent",
                        "ChineseDialect": "Auto",
                    }
                    cp = requests.post(
                        f"{url}/profiles",
                        headers=self._headers(),
                        data={
                            "name": "Indian Male Narrator",
                            "ref_text": "Hello and welcome. Today we explore how AI systems work.",
                            "instruct": "male, young adult, low pitch, indian accent",
                            "language": "Hindi",
                            "seed": "42",
                            "kind": "design",
                            "vd_states": json.dumps(vd),
                            "engine": self.model,
                        },
                        timeout=timeout,
                    )
                    if cp.status_code == 200:
                        created = cp.json()
                        new_id = str(created.get("id") or "").strip()
                        if new_id:
                            matched = {
                                "id": new_id,
                                "name": "Indian Male Narrator",
                                "kind": "design",
                                "seed": 42,
                                "is_locked": False,
                                "has_ref": False,
                            }
                            with self._meta_lock:
                                self._meta_cache.clear()
                                self._profile_cache[new_id] = matched
                            db.log("INFO", "VoiceStudio", f"Provisioned Designed profile 'Indian Male Narrator' ({new_id})")

                if matched is not None:
                    pid = matched["id"]
                    if lock_voice and matched.get("kind") == "design" and not matched.get("has_ref"):
                        self._lock_designed_profile(pid, seed=int(matched.get("seed") or 42))
                    return pid
            except Exception:
                pass
            return raw

    def synthesize_speech(
        self,
        text: str,
        output_path: Path,
        voice: Optional[str] = None,
        model: Optional[str] = None,
        language: Optional[str] = None,
        speed: float = 1.0,
        instructions: Optional[str] = None,
        seed: Optional[int] = None,
        response_format: str = "mp3",
        timeout: Optional[int] = None,
    ) -> Path:
        """Calls VoiceStudio `POST /v1/audio/speech` and validates returned audio bytes."""
        chosen_model = (model or self.model).strip()
        chosen_voice = (voice or self.voice).strip()
        fmt = (response_format or "mp3").strip().lower()
        payload: Dict[str, Any] = {
            "model": chosen_model,
            "voice": chosen_voice,
            "input": text,
            "speed": round(max(0.25, min(4.0, float(speed))), 3),
            "response_format": fmt,
            "denoise": True,
        }
        if language:
            payload["language"] = language
        if instructions:
            payload["instructions"] = instructions
        if seed is not None:
            payload["seed"] = int(seed)

        resp = requests.post(
            f"{self.base_url}/v1/audio/speech",
            headers=self._headers({"Content-Type": "application/json"}),
            json=payload,
            timeout=timeout or self.timeout_sec,
        )
        if resp.status_code != 200:
            err_detail = resp.text[:400]
            try:
                body = resp.json()
                err_detail = (body.get("error") or {}).get("message") or body.get("detail") or err_detail
            except Exception:
                pass
            raise RuntimeError(f"VoiceStudio TTS HTTP {resp.status_code}: {err_detail}")

        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype or len(resp.content) < 512:
            raise RuntimeError(f"VoiceStudio returned invalid audio payload ({ctype}, {len(resp.content)} bytes)")

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(f".tmp{out.suffix}")
        tmp.write_bytes(resp.content)
        tmp.replace(out)
        return out

    def transcribe_word_timings(
        self,
        audio_path: Path,
        language: Optional[str] = None,
        timeout: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        Optionally extracts real Whisper word-level timestamps from VoiceStudio's
        `POST /v1/audio/transcriptions` (`verbose_json`, `timestamp_granularities=word`).
        Returns `[]` silently if ASR isn't installed so proportional duration alignment can run seamlessly.
        """
        p = Path(audio_path)
        if not p.exists() or p.stat().st_size < 512:
            return []
        try:
            data: List[tuple] = [
                ("model", (None, "whisper-1")),
                ("response_format", (None, "verbose_json")),
                ("timestamp_granularities[]", (None, "word")),
            ]
            if language:
                data.append(("language", (None, language)))
            with open(p, "rb") as fh:
                mime = "audio/wav" if p.suffix.lower() == ".wav" else "audio/mpeg"
                resp = requests.post(
                    f"{self.base_url}/v1/audio/transcriptions",
                    headers=self._headers(),
                    files=[("file", (p.name, fh, mime)), *data],
                    timeout=timeout,
                )
            if resp.status_code != 200:
                return []
            payload = resp.json()
            words = []
            for w in payload.get("words") or []:
                txt = str(w.get("word") or "").strip()
                if not txt:
                    continue
                words.append({
                    "word": txt,
                    "start": round(float(w.get("start", 0.0)), 3),
                    "end": round(float(w.get("end", w.get("start", 0.0))), 3),
                })
            return words
        except Exception as exc:
            db.log("INFO", "VoiceStudio", f"ASR word alignment unavailable ({exc}); using proportional timing alignment")
            return []


voicestudio_client = VoiceStudioClient()


class VoiceStudioServerManager:
    """
    Headless Python process supervisor for running VoiceStudio's FastAPI + React Web UI
    (`http://127.0.0.1:3900`) directly under CyberShorts Mission Control without Electron.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._atexit_registered = False
        self._setup_lock = threading.Lock()
        self._setup_thread: Optional[threading.Thread] = None
        self._setup_state: str = "idle"  # idle | installing | completed | failed
        self._setup_message: str = ""

    def _host_is_windows(self) -> bool:
        return os.name == "nt"

    def _resolve_paths(self) -> Dict[str, Path]:
        is_windows = self._host_is_windows()
        storage_vs = config.BASE_DIR / "storage" / "voicestudio"
        res_override = os.getenv("VOICESTUDIO_RESOURCES_DIR", "").strip()
        py_override = os.getenv("VOICESTUDIO_PYTHON_EXE", "").strip()

        def _pick_backend_layout(cand: Optional[Path]) -> Optional[Tuple[Path, Path, Path, Path, Path]]:
            if not cand or not cand.exists():
                return None
            # Layout 1: packaged VoiceStudio desktop/headless resources dir (<root>/backend/main.py)
            if (cand / "backend" / "main.py").exists():
                res_dir = cand
                return (
                    res_dir,
                    res_dir / "backend",
                    res_dir / "backend" / "main.py",
                    res_dir / "frontend" / "dist",
                    res_dir / "bin",
                )
            # Layout 2: AppImage / Windows install root containing resources/backend/main.py
            if (cand / "resources" / "backend" / "main.py").exists():
                res_dir = cand / "resources"
                return (
                    res_dir,
                    res_dir / "backend",
                    res_dir / "backend" / "main.py",
                    res_dir / "frontend" / "dist",
                    res_dir / "bin",
                )
            return None

        if is_windows:
            local_app = Path(os.environ.get("LOCALAPPDATA", ""))
            prog_files = Path(os.environ.get("ProgramFiles", ""))
            res_candidates = [
                Path(res_override) if res_override else None,
                local_app / "Programs" / "VoiceStudio" / "resources",
                prog_files / "VoiceStudio" / "resources",
                storage_vs / "repo",
                config.BASE_DIR / "voicestudio",
            ]
            default_res = res_candidates[1] if str(local_app) else (storage_vs / "repo")
        else:
            home = Path.home()
            res_candidates = [
                Path(res_override) if res_override else None,
                storage_vs / "repo",
                config.BASE_DIR / "voicestudio",
                home / "VoiceStudio",
                Path("/opt/VoiceStudio"),
                home / ".local" / "share" / "VoiceStudio",
            ]
            default_res = res_candidates[1]

        resolved_layout = None
        for cand in res_candidates:
            resolved_layout = _pick_backend_layout(cand)
            if resolved_layout is not None:
                break

        if resolved_layout is not None:
            res_dir, backend_dir, main_py, frontend_dist, bin_dir = resolved_layout
        else:
            res_dir = default_res
            backend_dir = res_dir / "backend"
            main_py = backend_dir / "main.py"
            frontend_dist = res_dir / "frontend" / "dist"
            bin_dir = res_dir / "bin"

        if is_windows:
            local_app = Path(os.environ.get("LOCALAPPDATA", ""))
            py_candidates = [
                Path(py_override) if py_override else None,
                Path(r"D:\VoiceStudio\venv\Scripts\python.exe"),
                local_app / "VoiceStudio" / "venv" / "Scripts" / "python.exe",
                storage_vs / "venv" / "Scripts" / "python.exe",
                res_dir / ".venv" / "Scripts" / "python.exe",
                res_dir.parent / "venv" / "Scripts" / "python.exe",
            ]
            default_base = Path(r"D:\VoiceStudio") if Path(r"D:\VoiceStudio").exists() else storage_vs
            default_py = Path(r"D:\VoiceStudio\venv\Scripts\python.exe") if Path(r"D:\VoiceStudio").exists() else (storage_vs / "venv" / "Scripts" / "python.exe")
        else:
            home = Path.home()
            py_candidates = [
                Path(py_override) if py_override else None,
                storage_vs / "venv" / "bin" / "python",
                storage_vs / "venv" / "bin" / "python3",
                res_dir / ".venv" / "bin" / "python",
                res_dir / "venv" / "bin" / "python",
                res_dir.parent / "venv" / "bin" / "python",
                Path("/opt/VoiceStudio/venv/bin/python"),
                home / "VoiceStudio" / "venv" / "bin" / "python",
            ]
            default_base = storage_vs
            default_py = storage_vs / "venv" / "bin" / "python"

        py_exe = next((c for c in py_candidates if c and c.exists()), Path(py_override) if py_override else default_py)

        return {
            "resources": res_dir,
            "backend": backend_dir,
            "main_py": main_py,
            "frontend_dist": frontend_dist,
            "bin_dir": bin_dir,
            "python": py_exe,
            "data_dir": Path(os.getenv("OMNIVOICE_DATA_DIR") or str(default_base / "data")),
            "engines_dir": Path(os.getenv("OMNIVOICE_ENGINES_DIR") or str(default_base / "engines")),
            "cache_dir": Path(os.getenv("OMNIVOICE_CACHE_DIR") or str(default_base / "models")),
        }

    def is_runtime_installed(self) -> bool:
        p = self._resolve_paths()
        return p["python"].exists() and p["main_py"].exists()

    def is_managed_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def get_status(self) -> Dict[str, Any]:
        p = self._resolve_paths()
        installed = p["python"].exists() and p["main_py"].exists()
        with self._setup_lock:
            setup_state = self._setup_state
            setup_message = self._setup_message
        if installed and setup_state == "idle":
            setup_state = "completed"
        setup_cmd = (
            "scripts\\setup_voicestudio.ps1"
            if self._host_is_windows()
            else "bash scripts/setup_voicestudio_linux.sh"
        )
        return {
            "platform": "windows" if self._host_is_windows() else "posix",
            "runtime_installed": installed,
            "needs_setup": not installed,
            "setup_state": setup_state,
            "setup_message": setup_message,
            "setup_command": setup_cmd,
            "python_exe": str(p["python"]),
            "backend_main": str(p["main_py"]),
            "frontend_available": (p["frontend_dist"] / "index.html").exists(),
            "managed_running": self.is_managed_running(),
            "managed_pid": self._proc.pid if self.is_managed_running() else None,
            "auto_start": os.getenv("VOICESTUDIO_AUTO_START", "").strip().lower() in ("true", "1", "yes")
            if os.getenv("VOICESTUDIO_AUTO_START") is not None
            else getattr(config, "VOICESTUDIO_AUTO_START", True),
            "web_ui_url": voicestudio_client.base_url,
        }

    def install_runtime(self, wait: bool = False) -> Dict[str, Any]:
        """Installs headless VoiceStudio Python 3.11 backend on the current host (Windows or Linux/VPS)."""
        if self.is_runtime_installed():
            return {
                "started": False,
                "already_installed": True,
                "setup_state": "completed",
                "message": "VoiceStudio Python 3.11 runtime is already installed.",
            }

        parsed = urlparse(voicestudio_client.base_url)
        host = (parsed.hostname or "127.0.0.1").lower()
        if host not in ("127.0.0.1", "localhost", "::1"):
            return {
                "started": False,
                "setup_state": "failed",
                "error": f"Remote VOICESTUDIO_URL ({voicestudio_client.base_url}) configured; run VoiceStudio on that remote host or container instead.",
            }

        with self._setup_lock:
            if self._setup_state == "installing" and self._setup_thread and self._setup_thread.is_alive():
                return {
                    "started": False,
                    "already_installing": True,
                    "setup_state": "installing",
                    "message": self._setup_message or "VoiceStudio setup is already running in background.",
                }

            log_dir = config.BASE_DIR / "storage" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "voicestudio_setup.log"

            if self._host_is_windows():
                script = config.BASE_DIR / "scripts" / "setup_voicestudio.ps1"
                cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script)]
            else:
                script = config.BASE_DIR / "scripts" / "setup_voicestudio_linux.sh"
                cmd = ["bash", str(script)]

            if not script.exists():
                self._setup_state = "failed"
                self._setup_message = f"Setup script missing at {script}"
                return {"started": False, "setup_state": "failed", "error": self._setup_message}

            self._setup_state = "installing"
            self._setup_message = f"Installing headless VoiceStudio runtime via {script.name}..."

            def _runner():
                try:
                    db.log("INFO", "VoiceStudio", self._setup_message)
                    with open(log_path, "wb") as lf:
                        proc = subprocess.run(
                            cmd,
                            cwd=str(config.BASE_DIR),
                            stdout=lf,
                            stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL,
                            timeout=1800,
                        )
                    if proc.returncode == 0 and self.is_runtime_installed():
                        with self._setup_lock:
                            self._setup_state = "completed"
                            self._setup_message = "VoiceStudio headless Python 3.11 runtime installed."
                        db.log("INFO", "VoiceStudio", "VoiceStudio runtime installed successfully; auto-starting server...")
                        self.start_server(wait_ready=False)
                    else:
                        tail = ""
                        try:
                            tail = log_path.read_text(encoding="utf-8", errors="ignore")[-400:].strip()
                        except Exception:
                            pass
                        with self._setup_lock:
                            self._setup_state = "failed"
                            self._setup_message = f"Setup exited with code {proc.returncode}. {tail}".strip()
                        db.log("ERROR", "VoiceStudio", self._setup_message)
                except Exception as exc:
                    with self._setup_lock:
                        self._setup_state = "failed"
                        self._setup_message = f"Setup error: {exc}"
                    db.log("ERROR", "VoiceStudio", self._setup_message)

            if wait:
                _runner()
                return {
                    "started": True,
                    "setup_state": self._setup_state,
                    "message": self._setup_message,
                    "log_path": str(log_path),
                }

            self._setup_thread = threading.Thread(target=_runner, daemon=True)
            self._setup_thread.start()
            return {
                "started": True,
                "setup_state": "installing",
                "message": self._setup_message,
                "log_path": str(log_path),
            }

    def start_server(self, wait_ready: bool = False, timeout: float = 45.0) -> Dict[str, Any]:
        with self._lock:
            probe = voicestudio_client.probe_status(timeout=0.8)
            if probe.get("reachable"):
                return {
                    "started": False,
                    "already_running": True,
                    "reachable": True,
                    "healthy": probe.get("healthy", False),
                    "managed_pid": self._proc.pid if self.is_managed_running() else None,
                    "url": voicestudio_client.base_url,
                }

            parsed = urlparse(voicestudio_client.base_url)
            host = (parsed.hostname or "127.0.0.1").lower()
            port = parsed.port or 3900
            if host not in ("127.0.0.1", "localhost", "::1"):
                return {
                    "started": False,
                    "error": f"Remote VOICESTUDIO_URL ({voicestudio_client.base_url}) configured; local headless server not spawned.",
                }

            paths = self._resolve_paths()
            if not (paths["python"].exists() and paths["main_py"].exists()):
                hint = (
                    "Click 'Setup VS Web' in Mission Control or run: scripts\\setup_voicestudio.ps1"
                    if self._host_is_windows()
                    else "Click 'Setup VS Web' in Mission Control or run: bash scripts/setup_voicestudio_linux.sh"
                )
                return {
                    "started": False,
                    "needs_setup": True,
                    "error": (
                        f"VoiceStudio Python 3.11 runtime is not installed yet "
                        f"(expected {paths['python']} & {paths['main_py']}). {hint}. "
                        f"EdgeTTS male fallback remains active meanwhile."
                    ),
                }

            for d_key in ("data_dir", "engines_dir", "cache_dir"):
                paths[d_key].mkdir(parents=True, exist_ok=True)
            log_dir = config.BASE_DIR / "storage" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "voicestudio_backend.log"

            env = os.environ.copy()
            env.pop("OMNIVOICE_DESKTOP_CONTAINED", None)
            env["OMNIVOICE_PORT"] = str(port)
            env["OMNIVOICE_BIND_HOST"] = "127.0.0.1"
            env["OMNIVOICE_DATA_DIR"] = str(paths["data_dir"])
            env["OMNIVOICE_ENGINES_DIR"] = str(paths["engines_dir"])
            env["OMNIVOICE_CACHE_DIR"] = str(paths["cache_dir"])
            if paths["bin_dir"].exists():
                env["OMNIVOICE_GGUF_BIN_DIR"] = str(paths["bin_dir"])
            if (paths["frontend_dist"] / "index.html").exists():
                env["OMNIVOICE_FRONTEND_DIST"] = str(paths["frontend_dist"])
            env.setdefault("OMNIVOICE_ANALYTICS_DISABLED", "1")
            env["PYTHONUTF8"] = "1"
            env["PYTHONPATH"] = f"{paths['backend']}{os.pathsep}{paths['resources']}"

            log_fh = open(log_path, "ab")
            try:
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                self._proc = subprocess.Popen(
                    [str(paths["python"]), str(paths["main_py"])],
                    cwd=str(paths["backend"]),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    creationflags=creationflags,
                )
            finally:
                log_fh.close()

            if not self._atexit_registered:
                atexit.register(self.stop_server)
                self._atexit_registered = True
            db.log("INFO", "VoiceStudio", f"Started headless VoiceStudio Python Web Backend (PID {self._proc.pid}) at {voicestudio_client.base_url}")

        if wait_ready:
            deadline = time.time() + max(5.0, timeout)
            while time.time() < deadline:
                if not self.is_managed_running():
                    return {"started": False, "error": f"VoiceStudio backend exited early. Check {log_path}"}
                st = voicestudio_client.probe_status(timeout=1.0)
                if st.get("healthy"):
                    return {
                        "started": True,
                        "already_running": False,
                        "reachable": True,
                        "healthy": True,
                        "managed_pid": self._proc.pid,
                        "url": voicestudio_client.base_url,
                        "log_path": str(log_path),
                    }
                time.sleep(1.0)

        return {
            "started": True,
            "already_running": False,
            "managed_pid": self._proc.pid if self.is_managed_running() else None,
            "url": voicestudio_client.base_url,
            "log_path": str(log_path),
        }

    def stop_server(self) -> Dict[str, Any]:
        with self._lock:
            if not self.is_managed_running():
                self._proc = None
                return {"stopped": False, "reason": "No managed VoiceStudio backend running."}
            pid = self._proc.pid
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
            db.log("INFO", "VoiceStudio", f"Stopped headless VoiceStudio backend (PID {pid})")
            return {"stopped": True, "pid": pid}


voicestudio_server = VoiceStudioServerManager()

