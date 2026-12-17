import os
import re
import asyncio
from pathlib import Path
from fastapi import FastAPI, Request, BackgroundTasks, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles

import config
from config import (
    BASE_DIR,
    ENV_PATH,
    VIDEOS_DIR,
    MAX_VIDEOS_PER_DAY,
    YOUTUBE_POST_TIMES_UTC,
    INSTAGRAM_FB_POST_TIMES_IST,
    ROTATE_STYLES,
    TARGET_TOPICS,
    FREELLMAPI_ENABLED,
    YOUTUBE_SCHEDULE_MODE,
    INSTAGRAM_FB_SCHEDULE_MODE,
    PODCAST_AUTO_POST,
    MAX_PODCAST_SHORTS_PER_DAY,
    PODCAST_POST_TIMES_IST,
    THUMBNAILS_DIR,
)
from modules.database import db
from modules.pipeline import pipeline
from modules.researcher import researcher
from modules.sheets_sync import sheets_sync
from modules.style_rotator import style_rotator, VALID_VIDEO_STYLES
from modules.style_analyzer import style_analyzer
from modules.timing_manager import timing_manager
from modules.telegram_agent import telegram_agent
from modules.voicestudio_client import voicestudio_client, voicestudio_server
from modules.podcast_extractor import PodcastExtractor

app = FastAPI(title="CyberShorts AI VPS Mission Control", version="2.0.0")

templates_dir = BASE_DIR / "web" / "templates"
static_dir = BASE_DIR / "web" / "static"
templates = Jinja2Templates(directory=str(templates_dir))

if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

@app.get("/", response_class=HTMLResponse)
async def dashboard_home(request: Request):
    stats = db.get_stats()
    videos = db.get_all_videos(limit=50)
    logs = db.get_recent_logs(limit=30)
    sheet_url = sheets_sync.get_sheet_link()
    
    completed_today = db.get_completed_videos_count_today()
    completed_categories = db.get_completed_categories_today()
    schedule_data = timing_manager.get_status_summary()

    system_state = {
        "paused": telegram_agent.auto_post_paused,
        "completed_today": completed_today,
        "max_videos_per_day": MAX_VIDEOS_PER_DAY,
        "podcast_today": db.get_completed_podcast_shorts_count_today(),
        "max_podcast_shorts_per_day": MAX_PODCAST_SHORTS_PER_DAY,
        "podcast_queue": db.get_podcast_queue(limit=25),
        "podcast_cookies": PodcastExtractor.get_cookies_status(),
        "completed_categories": completed_categories,
        "has_ai": any("ai" in c.lower() or "frontier" in c.lower() for c in completed_categories),
        "has_cyber": any("cyber" in c.lower() or "offensive" in c.lower() or "pentest" in c.lower() for c in completed_categories),
        "schedule": schedule_data,
        "stats": stats,
        "config": {
            "max_videos_per_day": MAX_VIDEOS_PER_DAY,
            "youtube_slots_utc": YOUTUBE_POST_TIMES_UTC,
            "youtube_mode": YOUTUBE_SCHEDULE_MODE,
            "instagram_slots_ist": INSTAGRAM_FB_POST_TIMES_IST,
            "instagram_mode": INSTAGRAM_FB_SCHEDULE_MODE,
            "podcast_auto_post": PODCAST_AUTO_POST,
            "podcast_slots_ist": PODCAST_POST_TIMES_IST,
            "max_podcast_shorts_per_day": MAX_PODCAST_SHORTS_PER_DAY,
            "rotate_styles": ROTATE_STYLES,
            "video_style": style_rotator.get_video_style(),
            "learned_styles": style_analyzer.load_learned_styles(),
            "freellmapi_enabled": FREELLMAPI_ENABLED,
            "target_topics": TARGET_TOPICS,
            "voice_provider": os.getenv("VOICE_PROVIDER") or config.VOICE_PROVIDER,
            "voice_tone_mode": os.getenv("VOICE_TONE_MODE") or config.VOICE_TONE_MODE,
            "sound_effects_mode": os.getenv("SOUND_EFFECTS_MODE") or config.SOUND_EFFECTS_MODE,
            "voice_studio": {**voicestudio_client.probe_status(timeout=0.6), **voicestudio_server.get_status()},
        }
    }

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "stats": stats,
            "videos": videos,
            "logs": logs,
            "sheet_url": sheet_url,
            "state": system_state
        },
        headers={"Cache-Control": "no-store"},
    )

@app.post("/api/run-now")
async def trigger_run_now(background_tasks: BackgroundTasks):
    background_tasks.add_task(pipeline.run_cycle, limit=1)
    return JSONResponse({
        "status": "success",
        "message": "Automated pipeline cycle initiated! Generating video in background..."
    })

@app.post("/api/scrape-now")
async def trigger_scrape_now(background_tasks: BackgroundTasks):
    background_tasks.add_task(researcher.discover_and_save_trending)
    return JSONResponse({
        "status": "success",
        "message": "Scraper initiated across 40+ AI and Cybersecurity radar feeds."
    })

@app.post("/api/create-prompt")
async def create_prompt_api(request: Request, background_tasks: BackgroundTasks):
    """
    On-Demand Video Creation from Web UI.
    Generates English + Hindi editions and publishes immediately today.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}

    prompt_text = body.get("prompt", "").strip()
    category = body.get("category", "Frontier AI & Cybersecurity")

    if not prompt_text:
        return JSONResponse({"status": "error", "message": "Please enter a valid topic or prompt."}, status_code=400)

    # Launch background generation
    background_tasks.add_task(pipeline.create_video_from_prompt, prompt=prompt_text, bypass_daily_cap=True, category=category)
    db.log("INFO", "WebDashboard", f"Custom video creation requested from Web UI: '{prompt_text}' ({category})")

    return JSONResponse({
        "status": "success",
        "message": f"Video production started for: '{prompt_text[:50]}'! Monitor progress in Live Telemetry."
    })

@app.post("/api/podcast/analyze")
async def analyze_podcast_api(request: Request):
    """
    Analyzes a YouTube podcast URL and extracts metadata, chapters, transcript source,
    and top 1-5 viral short highlight moments for preview before/during rendering.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}

    youtube_url = (body.get("url") or body.get("youtube_url") or "").strip()
    clip_count = int(body.get("clip_count") or 3)
    focus_topic = (body.get("focus_topic") or "").strip()
    start_time = (body.get("start_time") or "").strip()
    end_time = (body.get("end_time") or "").strip()

    if not youtube_url:
        return JSONResponse({"status": "error", "message": "Please paste a valid YouTube podcast URL."}, status_code=400)

    from modules.podcast_extractor import podcast_extractor
    if not start_time and not end_time:
        t_off = podcast_extractor.extract_start_seconds(youtube_url)
        if t_off is not None and t_off > 0:
            start_time = podcast_extractor.format_timestamp(t_off)
            end_time = podcast_extractor.format_timestamp(t_off + 50.0)

    try:
        result = await asyncio.to_thread(
            pipeline.analyze_youtube_podcast,
            youtube_url=youtube_url,
            clip_count=clip_count,
            focus_topic=focus_topic,
            start_time=start_time,
            end_time=end_time
        )
        return JSONResponse({"status": "success", **result})
    except ValueError as ve:
        return JSONResponse({"status": "error", "message": str(ve)}, status_code=400)
    except Exception as e:
        db.log("ERROR", "WebDashboard", f"Podcast analysis error: {e}")
        return JSONResponse({"status": "error", "message": f"Failed to analyze podcast: {e}"}, status_code=500)

@app.post("/api/podcast/generate")
async def generate_podcast_shorts_api(request: Request, background_tasks: BackgroundTasks):
    """
    Generates 1-5 vertical 9:16 Shorts from a YouTube podcast URL (or selected highlights)
    with OrionEdits motion styles, speaker tracking, or Cyber 3D HUD layouts.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}

    youtube_url = (body.get("url") or body.get("youtube_url") or "").strip()
    if not youtube_url and not body.get("selected_highlights"):
        return JSONResponse({"status": "error", "message": "Please paste a valid YouTube podcast URL."}, status_code=400)

    from modules.podcast_extractor import podcast_extractor
    if youtube_url and not podcast_extractor.is_youtube_url(youtube_url):
        return JSONResponse({"status": "error", "message": "Invalid YouTube URL format. Use a youtube.com or youtu.be link."}, status_code=400)

    clip_count = max(1, min(5, int(body.get("clip_count") or 1)))
    language_mode = (body.get("language_mode") or "dual").strip()
    visual_style = (body.get("visual_style") or "orion_billboard").strip()
    audio_mode = (body.get("audio_mode") or "original_podcast_audio").strip()
    style_preset = (body.get("style_preset") or "auto").strip()
    orion_color = (body.get("orion_color") or "").strip() or None
    persons_override = (body.get("persons") or "").strip() or None
    focus_topic = (body.get("focus_topic") or "").strip()
    start_time = (body.get("start_time") or "").strip()
    end_time = (body.get("end_time") or "").strip()
    if youtube_url and not start_time and not end_time:
        t_off = podcast_extractor.extract_start_seconds(youtube_url)
        if t_off is not None and t_off > 0:
            start_time = podcast_extractor.format_timestamp(t_off)
            end_time = podcast_extractor.format_timestamp(t_off + 50.0)
    selected_highlights = body.get("selected_highlights")
    podcast_meta = body.get("podcast_meta")
    auto_publish = bool(body.get("auto_publish", False))

    if selected_highlights and isinstance(selected_highlights, list):
        clip_count = len(selected_highlights)

    background_tasks.add_task(
        pipeline.create_shorts_from_podcast,
        youtube_url=youtube_url or (podcast_meta or {}).get("url", ""),
        clip_count=clip_count,
        language_mode=language_mode,
        visual_style=visual_style,
        audio_mode=audio_mode,
        style_preset=style_preset,
        orion_color=orion_color,
        persons_override=persons_override,
        focus_topic=focus_topic,
        start_time=start_time,
        end_time=end_time,
        selected_highlights=selected_highlights,
        podcast_meta=podcast_meta,
        auto_publish=auto_publish
    )

    db.log(
        "INFO",
        "WebDashboard",
        f"Podcast-to-Shorts queued from Web UI ({clip_count} clip(s), lang={language_mode}, style={visual_style}, audio={audio_mode})"
    )

    return JSONResponse({
        "status": "success",
        "message": f"Podcast-to-Shorts started ({clip_count} Short(s), {visual_style}, {audio_mode})! Watch Live Telemetry & Queue below."
    })

@app.get("/api/podcast/queue")
async def get_podcast_queue_api():
    """Returns queued YouTube podcast URLs and daily 2x/day podcast quota state."""
    return JSONResponse({
        "status": "success",
        "items": db.get_podcast_queue(limit=50),
        "podcast_today": db.get_completed_podcast_shorts_count_today(),
        "max_podcast_shorts_per_day": MAX_PODCAST_SHORTS_PER_DAY,
        "podcast_slots_ist": PODCAST_POST_TIMES_IST,
    })

@app.post("/api/podcast/queue")
async def add_podcast_queue_api(request: Request):
    """Queues a YouTube podcast link for the 2x/day scheduled IST autopilot drops."""
    try:
        body = await request.json()
    except Exception:
        body = {}

    youtube_url = (body.get("url") or body.get("youtube_url") or "").strip()
    if not youtube_url:
        return JSONResponse({"status": "error", "message": "Please paste a valid YouTube podcast URL."}, status_code=400)

    from modules.podcast_extractor import podcast_extractor
    if not podcast_extractor.is_youtube_url(youtube_url):
        return JSONResponse({"status": "error", "message": "Invalid YouTube URL format."}, status_code=400)

    vid = podcast_extractor.extract_video_id(youtube_url) or ""
    style = (body.get("visual_style") or config.PODCAST_AUTO_STYLE or "orion_billboard").strip()
    audio_mode = (body.get("audio_mode") or config.PODCAST_AUTO_AUDIO_MODE or "original_podcast_audio").strip()
    language = (body.get("language_mode") or config.PODCAST_AUTO_LANGUAGE or "dual").strip()
    title = (body.get("title") or "").strip()
    start_sec = body.get("start_sec")
    end_sec = body.get("end_sec")
    if start_sec is None:
        t_off = podcast_extractor.extract_start_seconds(youtube_url)
        if t_off is not None and t_off > 0:
            start_sec = int(t_off)
            if end_sec is None:
                end_sec = start_sec + 50

    item_id = db.add_podcast_to_queue(
        youtube_url=youtube_url,
        video_id=vid,
        title=title or f"YouTube Podcast ({vid})",
        style=style,
        audio_mode=audio_mode,
        language=language,
        start_sec=start_sec,
        end_sec=end_sec,
    )
    db.log("INFO", "WebDashboard", f"Queued podcast link #{item_id} ({vid}) for 2x/day IST schedule ({PODCAST_POST_TIMES_IST}).")
    return JSONResponse({
        "status": "success",
        "item_id": item_id,
        "items": db.get_podcast_queue(limit=50),
        "message": f"Queued for 2x/day Podcast Shorts schedule ({', '.join(PODCAST_POST_TIMES_IST)} IST)!",
    })

@app.delete("/api/podcast/queue/{item_id}")
async def delete_podcast_queue_api(item_id: int):
    """Deletes an item from the scheduled podcast queue."""
    removed = db.delete_podcast_queue_item(item_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Queued podcast item not found.")
    return JSONResponse({
        "status": "success",
        "items": db.get_podcast_queue(limit=50),
        "message": f"Removed podcast queue item #{item_id}.",
    })

@app.post("/api/podcast/run-now")
async def run_podcast_autopilot_now_api(background_tasks: BackgroundTasks):
    """Triggers the 2x/day Podcast Shorts cycle right now (queued links first, otherwise RSS discovery)."""
    background_tasks.add_task(pipeline.run_podcast_cycle, limit=1)
    db.log("INFO", "WebDashboard", "Manual Podcast Shorts Autopilot cycle requested from Web UI.")
    return JSONResponse({
        "status": "success",
        "message": "Podcast Shorts Autopilot started in background! Watch Live Telemetry & Queue below.",
    })

@app.get("/api/podcast/cookies")
async def get_podcast_cookies_api():
    """Returns whether YouTube authentication cookies.txt is configured on this server."""
    return JSONResponse({"status": "success", **PodcastExtractor.get_cookies_status()})

@app.post("/api/podcast/cookies")
async def save_podcast_cookies_api(request: Request):
    """Saves user-provided Netscape cookies.txt into persistent storage/youtube_cookies.txt for yt-dlp."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    raw_text = body.get("cookies_text") or ""
    try:
        status = PodcastExtractor.save_cookies_text(raw_text)
        db.log("INFO", "WebDashboard", f"Saved YouTube cookies ({status.get('cookie_count', 0)} entries) for podcast downloads.")
        return JSONResponse({
            "status": "success",
            **status,
            "message": f"Saved YouTube cookies ({status.get('cookie_count', 0)} entries)! Retry your podcast link now.",
        })
    except ValueError as err:
        return JSONResponse({"status": "error", "message": str(err)}, status_code=400)

@app.delete("/api/podcast/cookies")
async def delete_podcast_cookies_api():
    """Clears stored server YouTube cookies."""
    PodcastExtractor.clear_cookies()
    status = PodcastExtractor.get_cookies_status()
    db.log("INFO", "WebDashboard", "Cleared stored YouTube cookies.")
    return JSONResponse({"status": "success", **status, "message": "Cleared YouTube cookies."})

@app.get("/api/styles")
async def list_styles_api():
    """Returns all available visual layouts, OrionEdits styles, audio modes, and theme presets."""
    from modules.orion_styles import ORION_STYLE_CATALOG
    return JSONResponse({
        "orion_styles": [
            {"id": s["id"], "name": s["name"], "colors": list(s["colors"].keys()), "default_color": s["default_color"]}
            for s in ORION_STYLE_CATALOG
        ],
        "podcast_layouts": [
            {"id": "split_cyber_pip", "name": "Split-Screen: Podcast Persons + Cyber 3D"},
            {"id": "dual_speaker_stack", "name": "2-Person Podcast Vertical Stack (Host + Guest)"},
            {"id": "floating_pip_3d", "name": "Floating Speaker Cam PiP + Full Cyber 3D"},
            {"id": "cinema_blur_fill", "name": "Cinema Widescreen Persons (Blur-Fill)"},
            {"id": "podcast_clip", "name": "Full-Screen 9:16 Person Focus + Kinetic Subs"},
            {"id": "noir_podcast", "name": "Noir Monochrome 9:16 Podcast Persons"},
            {"id": "cyber_3d", "name": "Pure Cyber 3D & HUD (No Video Clip)"},
        ],
        "audio_modes": [
            {"id": "ai_voiceover", "name": "AI Viral Voiceover (VoiceStudio / EdgeTTS)"},
            {"id": "original_podcast_audio", "name": "Original Podcast Persons Voices + Kinetic Subs"},
            {"id": "hybrid_commentary", "name": "Hybrid: AI Tonal Hook + Original Podcast Voices"},
        ],
        "theme_presets": style_rotator.list_presets(),
    })

@app.post("/api/video-style")
async def set_video_style_api(request: Request):
    """Switches the global video aesthetic ('daily_alternating', 'vox_collage', 'explainer', 'zack_3d', 'saas_launch', 'dark_cyber', or custom:<slug>) and persists to .env."""
    try:
        body = await request.json()
    except Exception:
        body = {}

    requested = (body.get("video_style") or "").strip().lower()
    if requested in ("alternating", "daily", "vox_and_explainer", "split", "all_4"):
        requested = "daily_alternating"
    try:
        active = style_rotator.set_video_style(requested)
    except ValueError as err:
        return JSONResponse({"status": "error", "message": str(err)}, status_code=400)

    if ENV_PATH.exists():
        try:
            content = ENV_PATH.read_text(encoding="utf-8")
            if re.search(r"^VIDEO_STYLE=.*$", content, flags=re.MULTILINE):
                content = re.sub(r"^VIDEO_STYLE=.*$", f"VIDEO_STYLE={active}", content, flags=re.MULTILINE)
            else:
                content = content.rstrip() + f"\nVIDEO_STYLE={active}\n"
            ENV_PATH.write_text(content, encoding="utf-8")
        except Exception as env_err:
            db.log("WARNING", "WebDashboard", f"Could not persist VIDEO_STYLE to .env: {env_err}")

    db.log("INFO", "WebDashboard", f"Global video style updated to: {active}")
    msg = (
        "Daily alternating mode active: cycles Vox Collage -> Explainer -> Zack 3D -> SaaS Launch across daily videos."
        if active == "daily_alternating"
        else f"All future videos will now render in {active.replace('custom:', '').replace('_', ' ').title()} style."
    )
    return JSONResponse({
        "status": "success",
        "video_style": active,
        "message": msg
    })

@app.post("/api/analyze-style")
async def analyze_reference_style_api(request: Request):
    """Analyzes a reference video file or URL, generates STYLE_BIBLE_<slug>.md, and saves it as a reusable learned style."""
    try:
        body = await request.json()
    except Exception:
        body = {}

    source = (body.get("source") or "").strip()
    slug = (body.get("slug") or "custom_reference").strip()
    base_style = (body.get("base_style") or "").strip() or None
    if not source:
        return JSONResponse({"status": "error", "message": "Provide a valid local video path or URL in 'source'."}, status_code=400)
    try:
        profile = style_analyzer.analyze_reference_video(source=source, style_slug=slug, base_style_override=base_style)
        return JSONResponse({"status": "success", "profile": profile})
    except Exception as err:
        return JSONResponse({"status": "error", "message": str(err)}, status_code=400)

@app.post("/api/toggle-pause")
async def toggle_pause_api():
    """Toggles global auto-publishing state (holding in storage vs live release)."""
    telegram_agent.auto_post_paused = not telegram_agent.auto_post_paused
    state_str = "PAUSED (Holding public uploads)" if telegram_agent.auto_post_paused else "ACTIVE (Auto-publishing)"
    db.log("INFO", "WebDashboard", f"Publishing state updated via Web UI: {state_str}")
    return JSONResponse({
        "status": "success",
        "paused": telegram_agent.auto_post_paused,
        "message": f"Auto-publishing is now {state_str}"
    })

@app.get("/api/system-state")
async def get_system_state_api():
    completed_today = db.get_completed_videos_count_today()
    completed_categories = db.get_completed_categories_today()
    schedule_data = timing_manager.get_status_summary()
    return JSONResponse({
        "paused": telegram_agent.auto_post_paused,
        "completed_today": completed_today,
        "max_videos_per_day": MAX_VIDEOS_PER_DAY,
        "podcast_today": db.get_completed_podcast_shorts_count_today(),
        "max_podcast_shorts_per_day": MAX_PODCAST_SHORTS_PER_DAY,
        "podcast_auto_post": PODCAST_AUTO_POST,
        "podcast_slots_ist": PODCAST_POST_TIMES_IST,
        "podcast_cookies": PodcastExtractor.get_cookies_status(),
        "completed_categories": completed_categories,
        "has_ai": any("ai" in c.lower() or "frontier" in c.lower() for c in completed_categories),
        "has_cyber": any("cyber" in c.lower() or "offensive" in c.lower() or "pentest" in c.lower() for c in completed_categories),
        "video_style": style_rotator.get_video_style(),
        "voice_provider": os.getenv("VOICE_PROVIDER") or config.VOICE_PROVIDER,
        "voice_tone_mode": os.getenv("VOICE_TONE_MODE") or config.VOICE_TONE_MODE,
        "sound_effects_mode": os.getenv("SOUND_EFFECTS_MODE") or config.SOUND_EFFECTS_MODE,
        "voice_studio": {**voicestudio_client.probe_status(timeout=0.6), **voicestudio_server.get_status()},
        "schedule": schedule_data,
        "stats": db.get_stats()
    })

@app.get("/api/voice-studio/status")
async def get_voicestudio_status_api():
    """Returns live VoiceStudio REST server health, headless runtime status, hardware/engine, and available voices."""
    return JSONResponse({**voicestudio_client.probe_status(timeout=1.5), **voicestudio_server.get_status()})

@app.post("/api/voice-studio/setup")
async def setup_voicestudio_api(wait: bool = False):
    """Bootstraps headless VoiceStudio Python 3.11 runtime on this host in background."""
    res = voicestudio_server.install_runtime(wait=wait)
    status_code = 200 if res.get("setup_state") != "failed" else 400
    return JSONResponse({
        "status": "success" if status_code == 200 else "error",
        **res,
        "voice_studio": {**voicestudio_client.probe_status(timeout=0.8), **voicestudio_server.get_status()},
    }, status_code=status_code)

@app.post("/api/voice-studio/start")
async def start_voicestudio_api(wait: bool = False):
    """Starts headless VoiceStudio (:3900), or triggers background runtime setup if not yet installed."""
    res = voicestudio_server.start_server(wait_ready=wait, timeout=45.0)
    if res.get("needs_setup"):
        setup_res = voicestudio_server.install_runtime(wait=False)
        ok = setup_res.get("setup_state") != "failed"
        return JSONResponse({
            "status": "success" if ok else "error",
            "started": False,
            "installing": ok,
            "needs_setup": True,
            **setup_res,
            "url": voicestudio_client.base_url,
            "voice_studio": {**voicestudio_client.probe_status(timeout=0.8), **voicestudio_server.get_status()},
        }, status_code=200 if ok else 400)
    status_code = 200 if (res.get("started") or res.get("already_running")) else 400
    return JSONResponse({
        "status": "success" if status_code == 200 else "error",
        **res,
        "voice_studio": {**voicestudio_client.probe_status(timeout=1.0), **voicestudio_server.get_status()},
    }, status_code=status_code)

@app.post("/api/voice-studio/stop")
async def stop_voicestudio_api():
    """Stops the managed headless VoiceStudio Python Web Service."""
    res = voicestudio_server.stop_server()
    return JSONResponse({
        "status": "success",
        **res,
        "voice_studio": {**voicestudio_client.probe_status(timeout=0.8), **voicestudio_server.get_status()},
    })

@app.get("/api/voice-studio/models")
async def list_voicestudio_models_api():
    """Lists VoiceStudio TTS catalog, download status, disk headroom, and license requirements."""
    catalog = voicestudio_client.list_tts_models(timeout=8.0)
    status_code = 200 if catalog.get("ok") else 503
    return JSONResponse({
        "status": "success" if status_code == 200 else "error",
        **catalog,
        "voice_studio": {**voicestudio_client.probe_status(timeout=0.8), **voicestudio_server.get_status()},
    }, status_code=status_code)

@app.post("/api/voice-studio/models/install")
async def install_voicestudio_model_api(request: Request):
    """Proxies explicit model license acceptance + download request to headless VoiceStudio (:3900)."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    repo_id = str(body.get("repo_id") or "").strip()
    accept_license = bool(body.get("accept_license", False))
    engine = body.get("engine")
    if not repo_id:
        return JSONResponse({"status": "error", "error": "repo_id is required."}, status_code=400)

    res = voicestudio_client.install_model(
        repo_id=repo_id,
        accept_license=accept_license,
        engine=str(engine).strip() if engine else None,
    )
    ok = bool(res.get("started") or res.get("already_installed"))
    if ok and res.get("engine"):
        eng = str(res["engine"]).strip()
        os.environ["VOICESTUDIO_MODEL"] = eng
        config.VOICESTUDIO_MODEL = eng
    status_code = 200 if ok else (403 if res.get("license_required") else 400)
    return JSONResponse({
        "status": "success" if ok else "error",
        **res,
        "voice_studio": {**voicestudio_client.probe_status(timeout=0.8, force_refresh=True), **voicestudio_server.get_status()},
    }, status_code=status_code)

@app.post("/api/voice-studio/config")
async def set_voicestudio_config_api(request: Request):
    """Updates VOICE_PROVIDER, VOICE_TONE_MODE, SOUND_EFFECTS_MODE, and optional model/voice settings."""
    try:
        body = await request.json()
    except Exception:
        body = {}

    updates = {}
    if "voice_provider" in body:
        prov = str(body.get("voice_provider") or "").strip().lower()
        if prov not in ("auto", "voicestudio", "edgetts"):
            return JSONResponse({"status": "error", "message": "voice_provider must be auto, voicestudio, or edgetts"}, status_code=400)
        os.environ["VOICE_PROVIDER"] = prov
        config.VOICE_PROVIDER = prov
        updates["VOICE_PROVIDER"] = prov
    if "voice_tone_mode" in body:
        t_mode = str(body.get("voice_tone_mode") or "").strip().lower()
        if t_mode not in ("uniform", "expressive"):
            return JSONResponse({"status": "error", "message": "voice_tone_mode must be uniform or expressive"}, status_code=400)
        os.environ["VOICE_TONE_MODE"] = t_mode
        config.VOICE_TONE_MODE = t_mode
        updates["VOICE_TONE_MODE"] = t_mode
    if "sound_effects_mode" in body:
        s_mode = str(body.get("sound_effects_mode") or "").strip().lower()
        if s_mode not in ("clean", "bed_only", "cinematic"):
            return JSONResponse({"status": "error", "message": "sound_effects_mode must be clean, bed_only, or cinematic"}, status_code=400)
        os.environ["SOUND_EFFECTS_MODE"] = s_mode
        config.SOUND_EFFECTS_MODE = s_mode
        updates["SOUND_EFFECTS_MODE"] = s_mode
    for key, env_name in (("model", "VOICESTUDIO_MODEL"), ("voice", "VOICESTUDIO_VOICE"), ("hindi_voice", "VOICESTUDIO_HINDI_VOICE"), ("url", "VOICESTUDIO_URL")):
        if key in body and body[key] is not None:
            val = str(body[key]).strip()
            if key == "url":
                val = val.rstrip("/")
            os.environ[env_name] = val
            setattr(config, env_name, val)
            updates[env_name] = val

    if ENV_PATH.exists() and updates:
        try:
            content = ENV_PATH.read_text(encoding="utf-8")
            for k, v in updates.items():
                if re.search(rf"^{re.escape(k)}=.*$", content, flags=re.MULTILINE):
                    content = re.sub(rf"^{re.escape(k)}=.*$", f"{k}={v}", content, flags=re.MULTILINE)
                else:
                    content = content.rstrip() + f"\n{k}={v}\n"
            ENV_PATH.write_text(content, encoding="utf-8")
        except Exception as env_err:
            db.log("WARNING", "WebDashboard", f"Could not persist VoiceStudio config to .env: {env_err}")

    db.log("INFO", "WebDashboard", f"Voice provider configuration updated: {updates}")
    return JSONResponse({"status": "success", "updates": updates, "voice_studio": {**voicestudio_client.probe_status(timeout=1.0), **voicestudio_server.get_status()}})

@app.post("/api/voice-studio/lock")
async def lock_voicestudio_profile_api():
    """Locks active Designed VoiceStudio profile onto a reference take so voice identity never drifts across sentences."""
    locked_id = voicestudio_client.ensure_designed_indian_profile(voicestudio_client.voice, lock_voice=True)
    status = voicestudio_client.probe_status(timeout=1.5, force_refresh=True)
    ok = bool(status.get("profile_locked"))
    return JSONResponse({
        "status": "success" if ok else "pending",
        "profile_id": locked_id,
        "profile_locked": ok,
        "voice_studio": {**status, **voicestudio_server.get_status()},
    })

@app.get("/api/video/{job_id}/stream")
async def stream_video_api(job_id: int, edition: str = "global"):
    """Streams rendered MP4 video directly to browser player."""
    filename = f"short_{job_id}.mp4" if edition == "global" else f"short_instagram_{job_id}.mp4"
    video_path = VIDEOS_DIR / filename
    
    if not video_path.exists():
        # Fallback to standard short_{job_id}.mp4
        video_path = VIDEOS_DIR / f"short_{job_id}.mp4"
        
    if not video_path.exists():
        raise HTTPException(status_code=404, detail="Video file not found or still rendering.")
        
    return FileResponse(str(video_path), media_type="video/mp4", filename=filename)

@app.get("/api/video/{job_id}/download")
async def download_video_api(job_id: int, edition: str = "global"):
    """Downloads rendered MP4 video file as attachment."""
    filename = f"short_{job_id}.mp4" if edition == "global" else f"short_instagram_{job_id}.mp4"
    video_path = VIDEOS_DIR / filename
    if not video_path.exists():
        video_path = VIDEOS_DIR / f"short_{job_id}.mp4"
    if not video_path.exists():
        raise HTTPException(status_code=404, detail="Video file not found or still rendering.")
    return FileResponse(
        str(video_path),
        media_type="video/mp4",
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@app.get("/api/video/{job_id}/thumbnail")
async def video_thumbnail_api(job_id: int):
    """Serves the generated 9:16 JPEG cover thumbnail for a job."""
    video = db.get_video(job_id) or {}
    cand = Path(video["thumbnail_path"]) if video.get("thumbnail_path") else (THUMBNAILS_DIR / f"thumb_{job_id}.jpg")
    if not cand.exists():
        cand = THUMBNAILS_DIR / f"thumb_{job_id}.jpg"
    if not cand.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not generated yet.")
    return FileResponse(str(cand), media_type="image/jpeg", filename=f"thumb_{job_id}.jpg")

@app.get("/api/video/{job_id}/details")
async def video_details_api(job_id: int):
    """Returns detailed metadata, script, and prompt info for a job."""
    video = db.get_video(job_id)
    if not video:
        raise HTTPException(status_code=404, detail="Video record not found.")
    data = dict(video)
    data["has_global_video"] = (VIDEOS_DIR / f"short_{job_id}.mp4").exists()
    data["has_instagram_video"] = (VIDEOS_DIR / f"short_instagram_{job_id}.mp4").exists()
    thumb_candidate = Path(video["thumbnail_path"]) if video.get("thumbnail_path") else (THUMBNAILS_DIR / f"thumb_{job_id}.jpg")
    data["has_thumbnail"] = thumb_candidate.exists() or (THUMBNAILS_DIR / f"thumb_{job_id}.jpg").exists()
    data["thumbnail_endpoint"] = f"/api/video/{job_id}/thumbnail"
    return JSONResponse(data)

@app.delete("/api/video/{job_id}")
async def delete_video_api(job_id: int):
    """Deletes a video record and its associated physical files from disk."""
    video = db.get_video(job_id)
    if not video:
        raise HTTPException(status_code=404, detail="Video record not found.")

    # Remove physical media files from disk if they exist
    files_to_remove = [
        VIDEOS_DIR / f"short_{job_id}.mp4",
        VIDEOS_DIR / f"short_instagram_{job_id}.mp4",
        THUMBNAILS_DIR / f"thumb_{job_id}.jpg",
        BASE_DIR / "storage" / "audio" / f"speech_{job_id}.mp3",
        BASE_DIR / "storage" / "audio" / f"speech_88{job_id}.mp3",
        BASE_DIR / "storage" / "subtitles" / f"subs_{job_id}.ass",
        BASE_DIR / "storage" / "subtitles" / f"subs_88{job_id}.ass",
    ]
    if video.get("thumbnail_path"):
        files_to_remove.append(Path(video["thumbnail_path"]))
    for p in files_to_remove:
        try:
            if p.exists():
                p.unlink()
        except Exception as fe:
            db.log("WARNING", "WebDashboard", f"Could not remove file {p.name}: {fe}")

    deleted = db.delete_video(job_id)
    db.log("INFO", "WebDashboard", f"Deleted video job #{job_id} ('{video.get('title', '')[:40]}')")
    return JSONResponse({
        "status": "success",
        "message": f"Video job #{job_id} and all rendered media files have been deleted successfully."
    })

@app.post("/api/video/{job_id}/retry")
async def retry_video_api(job_id: int, background_tasks: BackgroundTasks):
    """Re-initiates and reruns a failed video job in the background."""
    video = db.get_video(job_id)
    if not video:
        raise HTTPException(status_code=404, detail=f"Video job #{job_id} not found.")

    background_tasks.add_task(pipeline.retry_video_job, job_id=job_id)
    db.log("INFO", "WebDashboard", f"Re-initiate requested for Job #{job_id} ('{video.get('title', '')[:40]}')")

    return JSONResponse({
        "status": "success",
        "message": f"Job #{job_id} has been re-initiated! Production is running in the background."
    })

@app.post("/api/video/{job_id}/publish/{platform}")
async def publish_video_platform_api(job_id: int, platform: str):
    """
    Manually publishes a video to a specific platform (or all) immediately without fixed scheduled times.
    Runs via threadpool and returns actual per-platform URLs/errors so UI shows real status immediately.
    """
    video = db.get_video(job_id)
    if not video:
        raise HTTPException(status_code=404, detail=f"Video job #{job_id} not found.")

    target = platform.lower().strip()
    valid_platforms = ["youtube", "instagram", "facebook", "all"]
    if target not in valid_platforms:
        raise HTTPException(status_code=400, detail=f"Invalid platform '{platform}'. Choose from: {valid_platforms}")

    db.log("INFO", "WebDashboard", f"Manual publish requested for Job #{job_id} -> {target.upper()} (Immediate)")
    res = await asyncio.to_thread(pipeline.publish_video_to_platform, job_id=job_id, platform=target, immediate=True)
    status_code = 200 if res.get("status") in ("success", "partial") else 400
    return JSONResponse(res, status_code=status_code)

@app.get("/api/stats")
async def get_stats_api():
    return JSONResponse(db.get_stats())

@app.get("/api/videos")
async def get_videos_api(limit: int = 50):
    return JSONResponse(db.get_all_videos(limit=limit))

@app.get("/api/logs")
async def get_logs_api(limit: int = 80):
    return JSONResponse(db.get_recent_logs(limit=limit))

@app.get("/api/schedule")
async def get_schedule_api():
    return JSONResponse(timing_manager.get_status_summary())

