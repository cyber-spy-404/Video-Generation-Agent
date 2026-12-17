import os
import concurrent.futures
from typing import Dict, Any, List, Optional, Tuple
import config
from config import VOICE_NAME, MAX_VIDEOS_PER_DAY
from modules.database import db
from modules.researcher import researcher
from modules.scriptwriter import scriptwriter
from modules.voice_engine import voice_engine
from modules.subtitles import subtitle_engine
from modules.video_compositor import video_compositor
from modules.storage_uploader import storage_uploader
from modules.youtube_uploader import youtube_uploader
from modules.instagram_uploader import instagram_uploader
from modules.facebook_uploader import facebook_uploader
from modules.sheets_sync import sheets_sync
from modules.style_rotator import style_rotator
from modules.style_analyzer import style_analyzer
from modules.quality_inspector import quality_inspector
from modules.discord_notifier import discord_notifier
from modules.timing_manager import timing_manager
from modules.podcast_extractor import podcast_extractor
from modules.orion_styles import is_orion_style, orion_renderer
from modules.thumbnail_generator import thumbnail_generator

class PipelineOrchestrator:
    def __init__(self, max_concurrent: int = 2):
        self.max_concurrent = max_concurrent
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_concurrent)

    def _create_and_store_thumbnail(
        self,
        job_id: int,
        video_path: Optional[str],
        title: str,
        category: str = "Tech",
        hook: str = "",
        style_id: str = "vox_collage",
        source_type: str = "article",
        persons_label: str = "",
        upload_cloud: bool = True,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Generates a 9:16 JPEG thumbnail for any video type, uploads to Telegram/cloud if enabled, and saves to DB."""
        thumb_path: Optional[str] = None
        thumb_url: Optional[str] = None
        try:
            thumb_path = thumbnail_generator.generate_thumbnail(
                job_id=job_id,
                video_path=video_path,
                title=title,
                category=category,
                hook=hook,
                style_id=style_id,
                source_type=source_type,
                persons_label=persons_label,
            )
            if thumb_path and upload_cloud:
                thumb_url = storage_uploader.upload_image(thumb_path, caption=f"🖼️ Cover Thumbnail: {title}")
            db.update_video(job_id, thumbnail_path=thumb_path, thumbnail_url=thumb_url)
        except Exception as t_err:
            db.log("WARNING", "Pipeline", f"Thumbnail step skipped for Job #{job_id}: {t_err}")
        return thumb_path, thumb_url

    def process_article(
        self,
        article: Dict[str, Any],
        bypass_daily_cap: bool = False,
        existing_job_id: Optional[int] = None,
        publish: bool = True,
        video_style: Optional[str] = None,
        daily_slot: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Executes complete production lifecycle for a single cybersecurity / tech news story:
        1. Scripting -> 2. Audio -> 3. Subtitles -> 4. Composition ->
        5. Cloud Storage -> 6. YouTube Studio -> 7. Instagram -> 8. Google Sheets
        """
        article_url = article["url"]
        title = article["title"]
        category = article.get("category", "Cybersecurity")

        # Check hard daily limit cap
        completed_today = db.get_completed_videos_count_today()
        if not bypass_daily_cap and completed_today >= config.MAX_VIDEOS_PER_DAY:
            db.log(
                "WARNING",
                "Pipeline",
                f"Daily limit reached ({completed_today}/{config.MAX_VIDEOS_PER_DAY} videos completed today). Skipping article: {title[:50]}"
            )
            return None

        if existing_job_id is not None:
            job_id = existing_job_id
            db.update_video(job_id, status="queued", error_message=None)
            db.log("INFO", "Pipeline", f"Re-initiating production for Job #{job_id}: '{title[:50]}'...")
        else:
            job_id = db.create_video_job(title=title, article_url=article_url)
            db.log("INFO", "Pipeline", f"Initiating production for: {title[:60]}... (Today's count: {completed_today}/{config.MAX_VIDEOS_PER_DAY})")

        db.update_article_status(article_url, "processing")

        try:
            # 1. Generate High-Retention Viral Script
            db.update_video(job_id, status="scripting")
            script_data = scriptwriter.generate_script(article, job_id=job_id)
            script_text = script_data["script"]
            hook = script_data.get("hook", "")
            video_title = script_data.get("title", title)
            tags = script_data.get("tags", ["cybersecurity", "shorts", "tech"])
            description = script_data.get("description", "")

            db.update_video(
                job_id,
                title=video_title,
                hook=hook,
                script=script_text,
                status="scripted"
            )

            # Select Daily & Intra-Day Dynamic Style Preset + Load Style Bible
            # ('daily_alternating' -> vox_collage -> explainer -> zack_3d -> saas_launch)
            style = style_rotator.get_style_for_job(job_id, video_style=video_style, daily_slot=daily_slot)
            visual_style = style.get("visual_style", "vox_collage")
            subtitle_style = style.get("subtitle_style", visual_style)
            db.log("INFO", "Pipeline", f"Job #{job_id} style: {style['style_summary']}")

            # 2. Synthesize Free Neural Audio + Word Timings (with Hard Silence & Reaction SFX)
            db.update_video(job_id, status="voice_synthesis")
            audio_path, word_timings = voice_engine.generate_speech(
                script_text,
                job_id,
                voice=style["voice"],
                rate=style["voice_rate"],
                pitch=style["voice_pitch"],
                visual_style=visual_style,
            )
            db.update_video(job_id, audio_path=audio_path)

            # 2B. Pre-Render Shot Plan (/plan + STYLE_BIBLE check)
            est_dur = video_compositor.get_audio_duration(audio_path) + 0.8
            plan = style_analyzer.create_shot_plan(job_id, video_title, script_text, visual_style, est_dur)
            db.log("INFO", "Pipeline", f"Planned {plan['shot_count']} shots for Job #{job_id} ({visual_style}, bible={plan['bible_loaded']})")

            # 3. Generate Word-by-Word Highlighted Subtitles (.ass) with active video style
            db.update_video(job_id, status="subtitling")
            subs_path = subtitle_engine.generate_ass_subtitles(
                word_timings,
                job_id,
                font_name=style["font_name"],
                font_size=style["font_size"],
                highlight_color=style["highlight_color"],
                subtitle_style=subtitle_style
            )
            db.update_video(job_id, subtitles_path=subs_path)

            # 4. Parallel Stage: Render EN Video + Prep Hindi/Hinglish Script, Voice & Subtitles concurrently
            db.update_video(job_id, status="rendering")

            def _render_en_and_qa():
                vp = video_compositor.compose_video(
                    job_id=job_id,
                    title=video_title,
                    category=category,
                    audio_path=audio_path,
                    subtitles_path=subs_path,
                    font_path=style.get("font_path"),
                    border_color=style.get("badge_border_rgb", (37, 99, 235, 240)),
                    script_text=script_text,
                    word_timings=word_timings,
                    output_filename=f"short_{job_id}.mp4",
                    visual_style=visual_style
                )
                quality_inspector.inspect_and_fix_video(vp, job_id=job_id, target_lufs=-14.0)
                return vp

            def _prep_hinglish_assets():
                hi_job_id = int(f"88{job_id}")
                db.log("INFO", "Pipeline", f"Crafting Hindi Voice + Hinglish Subtitles for Instagram Reels (Job #{job_id})...")
                hindi_script = scriptwriter.generate_hindi_hinglish_script(script_data, article, job_id=job_id)
                audio_hi_path, timings_hi = voice_engine.generate_speech(
                    hindi_script["hindi_speech"],
                    job_id=hi_job_id,
                    voice=style.get("hindi_voice", "hi-IN-MadhurNeural"),
                    rate=config.VOICE_RATE,
                    pitch=style.get("hindi_pitch", config.VOICE_PITCH),
                    visual_style=visual_style,
                )
                duration_hi = video_compositor.get_audio_duration(audio_hi_path)
                hinglish_timings = subtitle_engine.align_text_to_word_timings(
                    hindi_script["hinglish_subtitles"],
                    timings_hi,
                    duration_hi
                )
                ig_highlight = (
                    style["highlight_color"]
                    if visual_style in ("vox_collage", "explainer", "zack_3d", "saas_launch")
                    else "&H00F755A8&"
                )
                subs_hi_path = subtitle_engine.generate_ass_subtitles(
                    hinglish_timings,
                    job_id=hi_job_id,
                    font_name=style["font_name"],
                    font_size=style["font_size"],
                    highlight_color=ig_highlight,
                    subtitle_style=subtitle_style
                )
                return {
                    "hi_job_id": hi_job_id,
                    "hindi_script": hindi_script,
                    "audio_hi_path": audio_hi_path,
                    "hinglish_timings": hinglish_timings,
                    "subs_hi_path": subs_hi_path,
                }

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as stage_pool:
                fut_en = stage_pool.submit(_render_en_and_qa)
                fut_hi_prep = stage_pool.submit(_prep_hinglish_assets)
                video_path = fut_en.result()
                db.update_video(job_id, video_path=video_path, status="rendered")

                # 4B. Render Instagram/FB Hinglish Edition + Draft-1 QA Inspection
                ig_video_path = video_path
                hindi_caption = script_text
                try:
                    hi_assets = fut_hi_prep.result()
                    hindi_script = hi_assets["hindi_script"]
                    ig_video_path = video_compositor.compose_video(
                        job_id=hi_assets["hi_job_id"],
                        title=hindi_script.get("title", video_title),
                        category=category,
                        audio_path=hi_assets["audio_hi_path"],
                        subtitles_path=hi_assets["subs_hi_path"],
                        font_path=style.get("font_path"),
                        border_color=style.get("badge_border_rgb", (37, 99, 235, 240)),
                        script_text=hindi_script.get("hinglish_subtitles"),
                        word_timings=hi_assets["hinglish_timings"],
                        output_filename=f"short_instagram_{job_id}.mp4",
                        visual_style=visual_style
                    )
                    quality_inspector.inspect_and_fix_video(ig_video_path, job_id=hi_assets["hi_job_id"], target_lufs=-14.0)
                    hindi_caption = hindi_script.get("caption", script_text)
                    db.log("INFO", "Pipeline", f"Instagram Edition rendered: short_instagram_{job_id}.mp4 (Hindi Voice + Hinglish Subtitles, Style: {visual_style})")
                except Exception as hi_err:
                    db.log("WARNING", "Pipeline", f"Instagram Hindi/Hinglish generation fallback: {hi_err}")
                    ig_video_path = video_path

            if not publish:
                self._create_and_store_thumbnail(
                    job_id=job_id,
                    video_path=video_path,
                    title=video_title,
                    category=category,
                    hook=hook,
                    style_id=visual_style,
                    source_type="article",
                    upload_cloud=False,
                )
                db.update_video(job_id, ig_video_path=ig_video_path, status="rendered")
                db.update_article_status(article_url, "rendered")
                db.log("INFO", "Pipeline", f"Local preview render complete for Job #{job_id} (publish=False; no social upload performed).")
                return db.get_video(job_id)

            # Generate & backup 9:16 cover thumbnail for all platforms
            thumb_path, thumb_url = self._create_and_store_thumbnail(
                job_id=job_id,
                video_path=video_path,
                title=video_title,
                category=category,
                hook=hook,
                style_id=visual_style,
                source_type="article",
                upload_cloud=True,
            )

            # 5. Free Unlimited Cloud Storage (Telegram Bot / Cloud)
            db.update_video(job_id, status="uploading_storage")
            storage_url = storage_uploader.upload_video(video_path, video_title, category)
            db.update_video(job_id, storage_url=storage_url)

            # Upload Instagram/Facebook Hinglish Edition to Cloud Storage if separate
            ig_storage_url = storage_url
            if ig_video_path and ig_video_path != video_path and os.path.exists(ig_video_path):
                db.log("INFO", "Pipeline", f"Uploading Instagram Hinglish edition to Cloud Storage...")
                ig_uploaded = storage_uploader.upload_video(ig_video_path, f"{video_title} (Hinglish)", category)
                if ig_uploaded:
                    ig_storage_url = ig_uploaded
            db.update_video(job_id, ig_storage_url=ig_storage_url, ig_video_path=ig_video_path)

            # 6, 7 & 8: Simultaneous Distribution (YouTube Shorts, Instagram Reels & Facebook)
            yt_res = None
            ig_url = None
            fb_url = None

            # Check if owner requested "don't post" via Telegram Agent
            from modules.telegram_agent import telegram_agent
            if telegram_agent.auto_post_paused:
                db.log("WARNING", "Pipeline", f"Auto-post paused by owner via Telegram. Holding public upload for Job #{job_id}.")
                telegram_agent.send_message(
                    f"🛑 *Video Job #{job_id} Completed & Held!*\n\n"
                    f"🎬 *Title:* {video_title}\n"
                    f"☁️ *Telegram Storage (EN):* {storage_url}\n"
                    f"☁️ *Telegram Storage (Hinglish):* {ig_storage_url}\n\n"
                    f"Public posting is PAUSED. Say *'post now'* or `/resume` to publish."
                )
                yt_url = "Held (Paused by User via Telegram)"
                ig_url = "Held (Paused by User via Telegram)"
            else:
                def task_youtube():
                    return youtube_uploader.upload_short(
                        video_path, video_title, description, tags, thumbnail_path=thumb_path
                    )

                def task_instagram():
                    return instagram_uploader.post_reel(
                        ig_video_path, ig_storage_url, video_title, hindi_caption,
                        thumbnail_path=thumb_path, thumbnail_url=thumb_url
                    )

                def task_facebook():
                    return facebook_uploader.post_video_reel(
                        ig_video_path, ig_storage_url, video_title, hindi_caption,
                        thumbnail_path=thumb_path
                    )

                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pub_executor:
                    future_yt = pub_executor.submit(task_youtube)
                    future_ig = pub_executor.submit(task_instagram)
                    future_fb = pub_executor.submit(task_facebook)

                    try:
                        yt_res = future_yt.result()
                    except Exception as e:
                        db.log("ERROR", "Pipeline", f"YouTube worker failed: {e}")

                    try:
                        ig_url = future_ig.result()
                    except Exception as e:
                        db.log("ERROR", "Pipeline", f"Instagram worker failed: {e}")

                    try:
                        fb_url = future_fb.result()
                    except Exception as e:
                        db.log("ERROR", "Pipeline", f"Facebook worker failed: {e}")

            yt_id = yt_res.get("id") if yt_res else None
            yt_url = yt_res.get("url") if yt_res else None
            yt_scheduled_info = ""
            if yt_res and yt_res.get("scheduled"):
                yt_scheduled_info = f" [Scheduled: {yt_res.get('schedule_summary')}]"

            # 9. Log Everything to Google Sheets
            word_count = len(script_text.split()) if script_text else 0
            key_used = script_data.get("key_used", "AI Model")
            try:
                duration_val = video_compositor.get_audio_duration(audio_path)
                duration_str = f"{duration_val:.1f}s"
            except Exception:
                duration_str = "40.0s"

            voice_profile = f"{style['voice']} ({style['voice_rate']}) | Font: {style['font_name']}"
            exec_summary = (
                f"Script ({word_count}w, {key_used}) -> Voice ({duration_str}, {style['voice']}) -> "
                f"Subtitles ({style['font_name']}, {style['name'].split('&')[0].strip()}) -> "
                f"Storage (Telegram Bot) -> YouTube ({'Published' + yt_scheduled_info if yt_url else 'Skipped'}) -> "
                f"Instagram ({'Live in IST window' if ig_url else 'Disabled'})"
            )

            video_record = db.get_video(job_id) or {}
            video_record.update({
                "job_id": job_id,
                "storage_url": storage_url,
                "youtube_url": (yt_url + yt_scheduled_info) if yt_url else "Skipped / Disabled",
                "instagram_url": ig_url or "Disabled",
                "facebook_url": fb_url or "Disabled",
                "status": "completed",
                "duration": duration_str,
                "word_count": f"{word_count} words",
                "key_used": key_used,
                "voice": voice_profile,
                "execution_log": exec_summary
            })
            sheets_sync.log_video_to_sheet(video_record, article)

            # 10. Send Rich Notification to Discord
            try:
                discord_notifier.send_video_update(video_record, article)
            except Exception as d_err:
                db.log("WARNING", "Pipeline", f"Discord update error: {d_err}")

            # Mark as completed in database
            db.update_video(
                job_id,
                youtube_id=yt_id,
                youtube_url=yt_url,
                instagram_url=ig_url,
                facebook_url=fb_url,
                sheet_synced=1,
                status="completed"
            )
            db.update_article_status(article_url, "completed")

            # Evaluate distribution success across enabled platforms
            yt_ok = bool(yt_url)
            ig_ok = bool(ig_url) or not config.INSTAGRAM_AUTO_POST
            fb_ok = bool(fb_url) or not config.FACEBOOK_AUTO_POST
            all_clean = (yt_ok and ig_ok and fb_ok)

            if all_clean:
                db.log("INFO", "Pipeline", f"All destination platforms posted successfully for Job #{job_id}. Cleaning up local temporary video files to preserve VPS disk space (permanent backup kept on Telegram Cloud).")
                try:
                    if video_path and os.path.exists(video_path):
                        os.remove(video_path)
                    if ig_video_path and ig_video_path != video_path and os.path.exists(ig_video_path):
                        os.remove(ig_video_path)
                except Exception as clean_err:
                    db.log("WARNING", "Pipeline", f"Cleanup note: {clean_err}")
            else:
                db.log("INFO", "Pipeline", f"Notice: One or more platform uploads encountered an issue (YT:{yt_ok}, IG:{ig_ok}, FB:{fb_ok}). Local video preserved for later retry after fixing credentials.")

            db.log("INFO", "Pipeline", f"Job #{job_id} successfully produced and distributed!")
            return db.get_video(job_id)

        except Exception as e:
            err_msg = str(e)
            db.log("ERROR", "Pipeline", f"Failed processing article: {err_msg}")
            db.update_video(job_id, status="error", error_message=err_msg)
            db.update_article_status(article_url, "failed")

            # Log failure to Google Sheets for full transparency
            fail_record = {
                "job_id": job_id,
                "title": title,
                "hook": "Error during generation",
                "storage_url": "",
                "youtube_url": "Failed",
                "instagram_url": "Failed",
                "facebook_url": "Failed",
                "status": "failed",
                "duration": "-",
                "word_count": "-",
                "key_used": "-",
                "voice": VOICE_NAME,
                "execution_log": f"Pipeline Error: {err_msg[:160]}"
            }
            try:
                sheets_sync.log_video_to_sheet(fail_record, article)
            except Exception:
                pass

            try:
                discord_notifier.send_error_alert(job_id, title, err_msg)
            except Exception:
                pass
            return None

    def run_cycle(self, limit: int = 1) -> int:
        """
        Runs one end-to-end automated cycle:
        1. Checks daily quota cap (MAX_VIDEOS_PER_DAY).
        2. Researches latest trending cybersecurity & tech news.
        3. Spawns worker jobs up to the remaining daily allowance.
        """
        completed_today = db.get_completed_videos_count_today()
        if completed_today >= config.MAX_VIDEOS_PER_DAY:
            db.log(
                "INFO",
                "Pipeline",
                f"Daily limit reached: {completed_today}/{config.MAX_VIDEOS_PER_DAY} videos already completed today. Standing by for next day."
            )
            print(f"[*] Daily limit reached ({completed_today}/{config.MAX_VIDEOS_PER_DAY} videos today). Standing by for next scheduled slot.")
            return 0

        remaining_allowed = config.MAX_VIDEOS_PER_DAY - completed_today
        effective_limit = min(limit, remaining_allowed)

        db.log("INFO", "Pipeline", f"Running automated cycle (Limit: {effective_limit}, Completed today: {completed_today}/{config.MAX_VIDEOS_PER_DAY})...")
        # 1. Trend research across AI and Cybersecurity
        researcher.discover_and_save_trending()

        # 2. Enforce Daily 1-and-1 Split: Once Frontier AI + Once Offensive Cybersecurity
        completed_categories = db.get_completed_categories_today()
        has_ai = any("ai" in cat.lower() or "frontier" in cat.lower() for cat in completed_categories)
        has_cyber = any("cyber" in cat.lower() or "offensive" in cat.lower() or "pentest" in cat.lower() for cat in completed_categories)

        pending = []
        if not has_ai:
            pending = db.get_pending_articles(limit=effective_limit, category="Frontier AI")
            if pending:
                db.log("INFO", "Pipeline", f"Selected daily drop track: Frontier AI ({len(pending)} articles pending).")

        if not pending and not has_cyber:
            pending = db.get_pending_articles(limit=effective_limit, category="Offensive Cybersecurity")
            if pending:
                db.log("INFO", "Pipeline", f"Selected daily drop track: Offensive Cybersecurity ({len(pending)} articles pending).")

        if not pending:
            pending = db.get_pending_articles(limit=effective_limit)

        if not pending:
            db.log("INFO", "Pipeline", "No pending articles found to process.")
            return 0

        db.log("INFO", "Pipeline", f"Processing {len(pending)} articles simultaneously (Workers: {self.max_concurrent})...")
        futures = [self.executor.submit(self.process_article, art) for art in pending]
        completed = 0
        for f in concurrent.futures.as_completed(futures):
            res = f.result()
            if res:
                completed += 1

        db.log("INFO", "Pipeline", f"Cycle completed. Successfully finished {completed}/{len(pending)} videos (Daily total: {completed_today + completed}/{config.MAX_VIDEOS_PER_DAY}).")
        return completed

    def run_podcast_cycle(self, limit: int = 1) -> int:
        """
        Runs the dedicated 2x/day Podcast Shorts cycle (separate from AI/Cyber daily video cap).
        Prioritizes links explicitly queued in Web UI (`podcast_queue`), then top fresh podcast RSS episodes.
        """
        completed_today = db.get_completed_podcast_shorts_count_today()
        max_pod = getattr(config, "MAX_PODCAST_SHORTS_PER_DAY", 2)
        if completed_today >= max_pod:
            db.log("INFO", "Pipeline", f"Daily podcast quota reached ({completed_today}/{max_pod}). Skipping podcast trigger.")
            return 0

        remaining = max(1, min(limit, max_pod - completed_today))
        produced = 0

        for _ in range(remaining):
            queued = db.get_next_queued_podcast()
            if queued:
                item_id = queued["id"]
                db.update_podcast_queue_item(item_id, status="processing")
                try:
                    start_t = podcast_extractor.format_timestamp(queued["start_sec"]) if queued.get("start_sec") is not None else ""
                    end_t = podcast_extractor.format_timestamp(queued["end_sec"]) if queued.get("end_sec") is not None else ""
                    res_list = self.create_shorts_from_podcast(
                        youtube_url=queued["youtube_url"],
                        clip_count=1,
                        language_mode=queued.get("language") or getattr(config, "PODCAST_AUTO_LANGUAGE", "dual"),
                        visual_style=queued.get("style") or getattr(config, "PODCAST_AUTO_STYLE", "orion_billboard"),
                        audio_mode=queued.get("audio_mode") or getattr(config, "PODCAST_AUTO_AUDIO_MODE", "original_podcast_audio"),
                        start_time=start_t,
                        end_time=end_t,
                        auto_publish=True,
                    )
                    if res_list:
                        db.update_podcast_queue_item(item_id, status="completed")
                        produced += len(res_list)
                        continue
                    db.update_podcast_queue_item(item_id, status="failed", error_message="No clip produced")
                except Exception as q_err:
                    db.update_podcast_queue_item(item_id, status="failed", error_message=str(q_err)[:240])
                    db.log("ERROR", "Pipeline", f"Queued podcast #{item_id} failed: {q_err}")
                continue

            # Auto-discover from verified podcast RSS feeds
            candidates = researcher.fetch_podcast_candidates(limit=15)
            chosen = next((c for c in candidates if not db.has_processed_podcast_video(c.get("video_id", ""))), None)
            if not chosen:
                db.log("INFO", "Pipeline", "No new unprocessed podcast RSS episodes available for autopilot drop.")
                break

            try:
                db.log("INFO", "Pipeline", f"Autopilot picked podcast episode: '{chosen['title'][:55]}' ({chosen['channel']})")
                res_list = self.create_shorts_from_podcast(
                    youtube_url=chosen["url"],
                    clip_count=1,
                    language_mode=getattr(config, "PODCAST_AUTO_LANGUAGE", "dual"),
                    visual_style=getattr(config, "PODCAST_AUTO_STYLE", "orion_billboard"),
                    audio_mode=getattr(config, "PODCAST_AUTO_AUDIO_MODE", "original_podcast_audio"),
                    auto_publish=True,
                )
                if res_list:
                    produced += len(res_list)
            except Exception as pod_err:
                db.log("ERROR", "Pipeline", f"Autopilot podcast run error: {pod_err}")

        db.log("INFO", "Pipeline", f"Podcast cycle finished: produced {produced} Short(s) (Daily podcast total: {completed_today + produced}/{max_pod}).")
        return produced

    def analyze_youtube_podcast(
        self,
        youtube_url: str,
        clip_count: int = 3,
        focus_topic: str = "",
        start_time: str = "",
        end_time: str = ""
    ) -> Dict[str, Any]:
        """Extracts podcast metadata, transcript, and top viral highlight moments."""
        podcast_data = podcast_extractor.extract_podcast_data(
            youtube_url,
            start_time=start_time or None,
            end_time=end_time or None
        )
        highlights = podcast_extractor.extract_viral_highlights(
            podcast_data,
            clip_count=clip_count,
            focus_topic=focus_topic
        )
        return {
            "podcast": {
                "video_id": podcast_data["video_id"],
                "url": podcast_data["url"],
                "title": podcast_data["title"],
                "channel": podcast_data["channel"],
                "persons": podcast_data.get("persons") or [podcast_data["channel"]],
                "persons_label": podcast_data.get("persons_label") or podcast_data["channel"],
                "duration": podcast_data["duration"],
                "duration_str": podcast_data["duration_str"],
                "thumbnail": podcast_data["thumbnail"],
                "chapters_count": len(podcast_data.get("chapters") or []),
                "segments_count": len(podcast_data.get("segments") or []),
                "transcript_source": podcast_data["transcript_source"],
                "segments": podcast_data.get("segments") or [],
            },
            "highlights": highlights
        }

    @staticmethod
    def _concat_audio_pair(first_mp3: str, second_mp3: str, output_mp3: str) -> None:
        """Concatenates two MP3 tracks with a clean 180ms transition pad."""
        import subprocess
        fc = "[0:a]apad=pad_dur=0.18[a0];[a0][1:a]concat=n=2:v=0:a=1[outa]"
        cmd = [
            video_compositor.ffmpeg_bin, "-y",
            "-i", first_mp3, "-i", second_mp3,
            "-filter_complex", fc, "-map", "[outa]",
            "-c:a", "libmp3lame", "-b:a", "192k",
            output_mp3
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def process_podcast_highlight(
        self,
        highlight: Dict[str, Any],
        podcast_meta: Dict[str, Any],
        language_mode: str = "dual",
        visual_style: str = "split_cyber_pip",
        audio_mode: str = "original_podcast_audio",
        style_preset: str = "auto",
        orion_color: Optional[str] = None,
        persons_override: Optional[str] = None,
        auto_publish: bool = False
    ) -> Optional[Dict[str, Any]]:
        """
        Produces a 9:16 Short from a YouTube podcast highlight featuring the podcast's persons/speakers
        with OrionEdits motion graphics (Billboard, Layercut, Spiral, Wine, Aurora) or Cyber 3D HUD layouts.
        Defaults to preserving the original podcast speakers' voices (English or Hindi) untouched.
        """
        import time
        from datetime import datetime
        from config import AUDIO_DIR

        clip_idx = highlight.get("clip_index", 1)
        start_sec = float(highlight.get("start_sec") or 0.0)
        end_sec = float(highlight.get("end_sec") or (start_sec + 45.0))
        time_range = f"{highlight.get('start_mmss', '00:00')}-{highlight.get('end_mmss', '00:45')}"
        category = highlight.get("category") or "Podcast Highlight"
        persons_label = (persons_override or podcast_meta.get("persons_label") or podcast_meta.get("channel") or "Podcast Speakers").strip()
        article_url = f"podcast://{podcast_meta['video_id']}/{clip_idx}/{int(time.time())}"

        article = {
            "url": article_url,
            "title": highlight.get("title") or podcast_meta.get("title", "Podcast Short"),
            "source": podcast_meta.get("channel", "YouTube Podcast"),
            "source_type": "podcast",
            "podcast_channel": persons_label,
            "category": category,
            "summary": highlight.get("key_takeaway") or highlight.get("transcript_excerpt") or "",
            "published_at": datetime.utcnow().isoformat(),
            "discovered_at": datetime.utcnow().isoformat(),
            "status": "processing"
        }
        db.insert_article(article)

        job_id = db.create_video_job(title=article["title"], article_url=article_url)
        db.update_video(
            job_id,
            source_type="podcast",
            podcast_url=podcast_meta.get("url", ""),
            clip_range=time_range,
            language_mode=f"{language_mode}:{audio_mode}:{visual_style}"
        )
        db.log("INFO", "Pipeline", f"Starting Podcast Short Job #{job_id} ({time_range}) | Persons: {persons_label} | Style: {visual_style} | Audio: {audio_mode}")

        temp_files: List[str] = []

        try:
            lang_norm = (language_mode or "dual").lower().strip()
            audio_norm = (audio_mode or "original_podcast_audio").lower().strip()
            style_norm = (visual_style or "split_cyber_pip").lower().strip()
            use_orion = is_orion_style(style_norm)

            style = style_rotator.get_style_for_job(job_id, style_id=style_preset)
            border_rgb = tuple(style.get("badge_border_rgb", (0, 229, 255, 210))[:3])
            db.log("INFO", "Pipeline", f"Podcast Job #{job_id} theme: {style['style_summary']}")

            # 1. Script & Metadata Preparation
            # For original_podcast_audio, keep the exact podcast words & highlight metadata (no AI voiceover rewrite).
            if audio_norm == "original_podcast_audio":
                video_title = highlight.get("title") or podcast_meta.get("title", "Podcast Short #Shorts")
                hook = highlight.get("hook_en") or (highlight.get("transcript_excerpt") or "")[:90]
                script_text = highlight.get("transcript_excerpt") or highlight.get("key_takeaway") or video_title
                tags = ["podcast", "shorts", "thespy"]
                description = f"{highlight.get('key_takeaway', '')}\n\nPodcast: {podcast_meta.get('title', '')} ({persons_label}) [{time_range}]\n#Shorts #Podcast"
                script_data = {"title": video_title, "hook": hook, "script": script_text, "tags": tags, "description": description}
            else:
                db.update_video(job_id, status="scripting")
                script_data = scriptwriter.generate_podcast_short_script(highlight, podcast_meta, job_id=job_id)
                script_text = script_data["script"]
                hook = script_data.get("hook", "")
                video_title = script_data.get("title", article["title"])
                tags = script_data.get("tags", ["podcast", "shorts", "thespy"])
                description = script_data.get("description", "")

            db.update_video(job_id, title=video_title, hook=hook, script=script_text, status="scripted")

            # Helper to build the styled background featuring the podcast persons
            def render_edition(
                ed_job_id: int,
                ed_title: str,
                ed_audio_path: str,
                ed_timings: List[Dict[str, Any]],
                ed_script_text: str,
                ed_subs_color: str,
                out_filename: str,
                pre_downloaded_raw: Optional[str] = None,
                preserve_sync: bool = False
            ) -> str:
                raw_dur = video_compositor.get_audio_duration(ed_audio_path)
                ed_dur = raw_dur if (preserve_sync and pre_downloaded_raw) else (raw_dur + 0.8)

                if use_orion:
                    raw_seg = pre_downloaded_raw
                    if not raw_seg:
                        raw_seg = podcast_extractor.download_raw_segment(
                            podcast_meta["url"], start_sec, end_sec, job_id=ed_job_id, with_audio=False
                        )
                        if raw_seg:
                            temp_files.append(raw_seg)
                    fallback_bg = None
                    if not raw_seg:
                        fallback_bg = video_compositor.generate_cyber_background_loop(
                            ed_dur, ed_job_id, script_text=ed_script_text, word_timings=ed_timings,
                            is_podcast=True, persons_label=persons_label
                        )
                        temp_files.append(fallback_bg)
                    out_mp4 = str(config.VIDEOS_DIR / out_filename)
                    return orion_renderer.render_orion_video(
                        job_id=ed_job_id,
                        style_id=style_norm,
                        raw_podcast_video=raw_seg,
                        audio_path=ed_audio_path,
                        word_timings=ed_timings,
                        script_text=ed_script_text,
                        persons_label=persons_label,
                        output_path=out_mp4,
                        ffmpeg_bin=video_compositor.ffmpeg_bin,
                        accent_color=orion_color,
                        fallback_cyber_bg=fallback_bg,
                        preserve_sync=preserve_sync
                    )

                # Standard Cyber 3D or Podcast Persons + Cyber HUD layouts
                subs_path = subtitle_engine.generate_ass_subtitles(
                    ed_timings,
                    ed_job_id,
                    font_name=style["font_name"],
                    font_size=style["font_size"],
                    highlight_color=ed_subs_color
                )
                custom_bg = None
                overlay_hud = False
                if style_norm != "cyber_3d":
                    cyber_base = None
                    if style_norm in ("split_cyber_pip", "floating_pip_3d"):
                        cyber_base = video_compositor.generate_cyber_background_loop(
                            ed_dur, ed_job_id, script_text=ed_script_text, word_timings=ed_timings,
                            is_podcast=True, persons_label=persons_label
                        )
                        temp_files.append(cyber_base)
                    persons_list = [p.strip() for p in persons_label.replace("&", ",").split(",") if p.strip()]
                    custom_bg = podcast_extractor.build_podcast_persons_background(
                        url=podcast_meta["url"],
                        start_sec=start_sec,
                        end_sec=end_sec,
                        job_id=ed_job_id,
                        visual_style=style_norm,
                        target_duration=ed_dur,
                        cyber_bg_path=cyber_base,
                        border_rgb=border_rgb,
                        pre_downloaded_raw=pre_downloaded_raw,
                        preserve_sync=preserve_sync,
                        persons=persons_list
                    )
                    if custom_bg:
                        temp_files.append(custom_bg)
                        # Add branded HUD frame on layouts that don't already have cyber_base HUD
                        overlay_hud = style_norm in ("dual_speaker_stack", "cinema_blur_fill", "podcast_clip", "noir_podcast")

                return video_compositor.compose_video(
                    job_id=ed_job_id,
                    title=ed_title,
                    category=category,
                    audio_path=ed_audio_path,
                    subtitles_path=subs_path,
                    font_path=style.get("font_path"),
                    border_color=style.get("badge_border_rgb", (0, 229, 255, 180)),
                    script_text=ed_script_text,
                    word_timings=ed_timings,
                    output_filename=out_filename,
                    custom_bg_video=custom_bg,
                    badge_label=f"PODCAST {time_range}",
                    persons_label=persons_label,
                    overlay_hud=overlay_hud,
                    preserve_sync=preserve_sync
                )

            video_path = None
            ig_video_path = None
            hindi_caption = description or script_text

            # Audio Mode: Original Podcast Voice (Uncut Real Speakers - Never changes voice) or Hybrid Hook
            if audio_norm in ("original_podcast_audio", "hybrid_commentary"):
                db.update_video(job_id, status="voice_synthesis")
                raw_av_mp4, orig_mp3, orig_dur = podcast_extractor.download_av_clip(
                    podcast_meta["url"], start_sec, end_sec, job_id=job_id
                )
                if raw_av_mp4:
                    temp_files.append(raw_av_mp4)

                if not orig_mp3 or not os.path.exists(orig_mp3):
                    if audio_norm == "original_podcast_audio":
                        raise RuntimeError(f"Could not extract original podcast audio segment ({time_range}) from YouTube URL.")
                    db.log("WARNING", "Pipeline", f"Original podcast audio unavailable for hybrid Job #{job_id}; falling back to AI tonal voiceover.")
                    audio_norm = "ai_voiceover"
                else:
                    raw_segs = podcast_meta.get("segments") or []
                    orig_timings = podcast_extractor.build_word_timings_from_segments(raw_segs, start_sec, end_sec, orig_dur)
                    if not orig_timings:
                        excerpt_txt = highlight.get("transcript_excerpt") or script_text
                        orig_timings = subtitle_engine.align_text_to_word_timings(excerpt_txt, [], orig_dur)

                    final_audio = orig_mp3
                    final_timings = orig_timings
                    final_script = " ".join(w["word"] for w in orig_timings) or script_text
                    use_sync = True

                    if audio_norm == "hybrid_commentary":
                        hook_text = highlight.get("hook_hinglish") if lang_norm == "hinglish" else (hook or highlight.get("hook_en") or script_text.split(".")[0])
                        hook_voice = "hi-IN-MadhurNeural" if lang_norm in ("hinglish", "dual") else "en-US-ChristopherNeural"
                        hook_mp3, hook_timings = voice_engine.generate_speech(hook_text, job_id=int(f"66{job_id}"), voice=hook_voice, rate="+22%")
                        hook_dur = video_compositor.get_audio_duration(hook_mp3)
                        merged_mp3 = str(AUDIO_DIR / f"podcast_hybrid_{job_id}.mp3")
                        self._concat_audio_pair(hook_mp3, orig_mp3, merged_mp3)
                        offset = hook_dur + 0.18
                        shifted_orig = [
                            {"word": w["word"], "start": round(w["start"] + offset, 3), "end": round(w["end"] + offset, 3)}
                            for w in orig_timings
                        ]
                        final_audio = merged_mp3
                        final_timings = hook_timings + shifted_orig
                        final_script = f"{hook_text} {final_script}"
                        use_sync = False

                    db.update_video(job_id, audio_path=final_audio, script=final_script, status="rendering")
                    video_path = render_edition(
                        ed_job_id=job_id,
                        ed_title=video_title,
                        ed_audio_path=final_audio,
                        ed_timings=final_timings,
                        ed_script_text=final_script,
                        ed_subs_color=style["highlight_color"],
                        out_filename=f"short_{job_id}.mp4",
                        pre_downloaded_raw=raw_av_mp4 if use_sync else None,
                        preserve_sync=use_sync
                    )
                    ig_video_path = video_path
                    db.update_video(job_id, video_path=video_path, ig_video_path=video_path, status="rendered")

            # Audio Mode A: Signature Tonal AI Voiceover (Dual EN+Hinglish, Hinglish MadhurNeural, or English)
            if audio_norm == "ai_voiceover":
                if lang_norm in ("dual", "english"):
                    db.update_video(job_id, status="voice_synthesis")
                    en_voice = style["voice"] if "hi-IN" not in style["voice"] else "en-US-ChristopherNeural"
                    en_rate = style["voice_rate"] if "hi-IN" not in style["voice"] else "+16%"
                    audio_path, word_timings = voice_engine.generate_speech(
                        script_text,
                        job_id,
                        voice=en_voice,
                        rate=en_rate,
                        pitch=style["voice_pitch"]
                    )
                    db.update_video(job_id, audio_path=audio_path, status="rendering")
                    video_path = render_edition(
                        ed_job_id=job_id,
                        ed_title=video_title,
                        ed_audio_path=audio_path,
                        ed_timings=word_timings,
                        ed_script_text=script_text,
                        ed_subs_color=style["highlight_color"],
                        out_filename=f"short_{job_id}.mp4"
                    )
                    db.update_video(job_id, video_path=video_path, status="rendered")

                if lang_norm in ("dual", "hinglish"):
                    db.update_video(job_id, status="voice_synthesis")
                    db.log("INFO", "Pipeline", f"Crafting hi-IN-MadhurNeural (+20% Tonal) Hinglish edition for Podcast Job #{job_id}...")
                    hindi_script = scriptwriter.generate_hindi_hinglish_script(script_data, article, job_id=job_id)
                    hi_jid = job_id if lang_norm == "hinglish" else int(f"88{job_id}")
                    audio_hi_path, timings_hi = voice_engine.generate_speech(
                        hindi_script["hindi_speech"],
                        job_id=hi_jid,
                        voice="hi-IN-MadhurNeural",
                        rate=config.VOICE_RATE
                    )
                    duration_hi = video_compositor.get_audio_duration(audio_hi_path)
                    hinglish_timings = subtitle_engine.align_text_to_word_timings(
                        hindi_script["hinglish_subtitles"],
                        timings_hi,
                        duration_hi
                    )
                    db.update_video(job_id, status="rendering")
                    hi_out_name = f"short_{job_id}.mp4" if lang_norm == "hinglish" else f"short_instagram_{job_id}.mp4"
                    rendered_hi = render_edition(
                        ed_job_id=hi_jid,
                        ed_title=hindi_script.get("title", video_title),
                        ed_audio_path=audio_hi_path,
                        ed_timings=hinglish_timings,
                        ed_script_text=hindi_script.get("hinglish_subtitles"),
                        ed_subs_color="&H00F755A8&" if style_preset == "auto" else style["highlight_color"],
                        out_filename=hi_out_name
                    )
                    hindi_caption = hindi_script.get("caption", script_text)

                    if lang_norm == "hinglish":
                        video_path = rendered_hi
                        ig_video_path = rendered_hi
                        db.update_video(job_id, audio_path=audio_hi_path, video_path=rendered_hi, ig_video_path=rendered_hi, status="rendered")
                    else:
                        ig_video_path = rendered_hi
                        db.update_video(job_id, ig_video_path=rendered_hi)
                else:
                    ig_video_path = video_path

            # Clean temporary intermediate files
            for tf in temp_files:
                if tf and os.path.exists(tf):
                    try:
                        os.remove(tf)
                    except Exception:
                        pass

            # Generate & store 9:16 cover thumbnail for Podcast Short
            thumb_path, thumb_url = self._create_and_store_thumbnail(
                job_id=job_id,
                video_path=video_path,
                title=video_title,
                category=category,
                hook=hook,
                style_id=style_norm,
                source_type="podcast",
                persons_label=persons_label,
                upload_cloud=auto_publish,
            )

            # Cloud Storage backup (optional if Telegram configured)
            storage_url = None
            ig_storage_url = None
            try:
                db.update_video(job_id, status="uploading_storage")
                storage_url = storage_uploader.upload_video(video_path, video_title, category)
                ig_storage_url = storage_url
                if ig_video_path and ig_video_path != video_path and os.path.exists(ig_video_path):
                    ig_uploaded = storage_uploader.upload_video(ig_video_path, f"{video_title} (Hinglish)", category)
                    if ig_uploaded:
                        ig_storage_url = ig_uploaded
                db.update_video(job_id, storage_url=storage_url, ig_storage_url=ig_storage_url)
            except Exception as st_err:
                db.log("WARNING", "Pipeline", f"Cloud storage upload skipped for Podcast Job #{job_id}: {st_err}")

            # Optional auto-publish
            yt_id = None
            yt_url = None
            ig_url = None
            fb_url = None
            from modules.telegram_agent import telegram_agent

            if auto_publish and not telegram_agent.auto_post_paused:
                try:
                    yt_res = youtube_uploader.upload_short(
                        video_path, video_title, description, tags, thumbnail_path=thumb_path
                    )
                    if yt_res:
                        yt_id = yt_res.get("id")
                        yt_url = yt_res.get("url")
                except Exception as e:
                    db.log("ERROR", "Pipeline", f"Podcast YouTube upload failed: {e}")

                try:
                    ig_url = instagram_uploader.post_reel(
                        ig_video_path, ig_storage_url, video_title, hindi_caption,
                        thumbnail_path=thumb_path, thumbnail_url=thumb_url
                    )
                except Exception as e:
                    db.log("ERROR", "Pipeline", f"Podcast Instagram upload failed: {e}")

                try:
                    fb_url = facebook_uploader.post_video_reel(
                        ig_video_path, ig_storage_url, video_title, hindi_caption,
                        thumbnail_path=thumb_path
                    )
                except Exception as e:
                    db.log("ERROR", "Pipeline", f"Podcast Facebook upload failed: {e}")
            elif auto_publish and telegram_agent.auto_post_paused:
                yt_url = "Held (Paused by User)"
                ig_url = "Held (Paused by User)"

            db.update_video(
                job_id,
                youtube_id=yt_id,
                youtube_url=yt_url,
                instagram_url=ig_url,
                facebook_url=fb_url,
                status="completed"
            )
            db.update_article_status(article_url, "completed")
            db.log("INFO", "Pipeline", f"Podcast Short Job #{job_id} completed successfully!")
            return db.get_video(job_id)

        except Exception as e:
            err_msg = str(e)
            db.log("ERROR", "Pipeline", f"Podcast Short Job #{job_id} failed: {err_msg}")
            db.update_video(job_id, status="error", error_message=err_msg)
            db.update_article_status(article_url, "failed")
            return None

    def create_shorts_from_podcast(
        self,
        youtube_url: str,
        clip_count: int = 1,
        language_mode: str = "dual",
        visual_style: str = "split_cyber_pip",
        audio_mode: str = "original_podcast_audio",
        style_preset: str = "auto",
        orion_color: Optional[str] = None,
        persons_override: Optional[str] = None,
        focus_topic: str = "",
        start_time: str = "",
        end_time: str = "",
        selected_highlights: Optional[List[Dict[str, Any]]] = None,
        podcast_meta: Optional[Dict[str, Any]] = None,
        auto_publish: bool = False
    ) -> List[Dict[str, Any]]:
        """
        End-to-end YouTube Podcast Link -> Viral Shorts Generator.
        Extracts viral podcast moments and renders each with podcast persons + OrionEdits / Cyber 3D styles.
        """
        db.log("INFO", "Pipeline", f"Podcast-to-Shorts triggered for {youtube_url} (clips={clip_count}, lang={language_mode}, style={visual_style}, audio={audio_mode})")

        if not selected_highlights or not podcast_meta:
            analysis = self.analyze_youtube_podcast(
                youtube_url=youtube_url,
                clip_count=clip_count,
                focus_topic=focus_topic,
                start_time=start_time,
                end_time=end_time
            )
            podcast_meta = analysis["podcast"]
            highlights = selected_highlights or analysis["highlights"]
        else:
            highlights = selected_highlights

        results: List[Dict[str, Any]] = []
        for hl in highlights[:max(1, min(5, int(clip_count or len(highlights))))]:
            res = self.process_podcast_highlight(
                highlight=hl,
                podcast_meta=podcast_meta,
                language_mode=language_mode,
                visual_style=visual_style,
                audio_mode=audio_mode,
                style_preset=style_preset,
                orion_color=orion_color,
                persons_override=persons_override,
                auto_publish=auto_publish
            )
            if res:
                results.append(res)

        db.log("INFO", "Pipeline", f"Podcast-to-Shorts completed {len(results)}/{len(highlights)} Short(s) for '{podcast_meta.get('title', '')[:45]}'.")
        return results

    def create_video_from_prompt(
        self,
        prompt: str,
        bypass_daily_cap: bool = True,
        category: Optional[str] = None,
        publish: bool = True,
        video_style: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Creates, renders, and optionally publishes a complete dual-language video based on a custom prompt.
        """
        import re
        import time
        from datetime import datetime
        raw_stripped = prompt.strip()
        resolved_video_style = video_style
        prefix_match = re.match(
            r"^/(?:orionedits-)?(explainer|vox-collage|zack-3d|saas-launch)\b\s*",
            raw_stripped,
            flags=re.IGNORECASE,
        )
        if resolved_video_style is None and prefix_match:
            resolved_video_style = prefix_match.group(1).lower().replace("-", "_")

        clean_prompt = re.sub(
            r"^/(?:orionedits-)?(?:explainer|vox-collage|zack-3d|saas-launch)\s*",
            "",
            raw_stripped,
            flags=re.IGNORECASE,
        ).strip()

        resolved_category = (category or "").strip()
        if not resolved_category:
            low = clean_prompt.lower()
            if any(k in low for k in ("ai", "llm", "deepseek", "openai", "claude", "gemini", "chip", "transistor")):
                resolved_category = "Frontier AI"
            elif any(k in low for k in ("cyber", "hack", "exploit", "cve", "spyware", "pentest", "sim swap", "authenticator")):
                resolved_category = "Cybersecurity & Technology"
            else:
                resolved_category = "General Documentary"

        custom_url = f"custom://prompt/{int(time.time())}"
        article = {
            "url": custom_url,
            "title": clean_prompt,
            "source": "Custom Owner Prompt",
            "category": resolved_category,
            "summary": f"In-depth visual breakdown requested by channel owner on: {clean_prompt}",
            "published_at": datetime.utcnow().isoformat(),
            "discovered_at": datetime.utcnow().isoformat(),
            "status": "pending"
        }
        db.insert_article(article)
        db.log("INFO", "Pipeline", f"Received custom prompt from owner: '{clean_prompt}' ({resolved_category}). Launching production...")
        return self.process_article(
            article,
            bypass_daily_cap=bypass_daily_cap,
            publish=publish,
            video_style=resolved_video_style,
        )

    def retry_video_job(self, job_id: int) -> Optional[Dict[str, Any]]:
        """
        Re-initiates and retries a failed (or stalled) video job.
        Bypasses daily limit cap so retrying a failed job is never blocked.
        """
        video = db.get_video(job_id)
        if not video:
            db.log("WARNING", "Pipeline", f"Cannot retry Job #{job_id}: record not found in database.")
            return None

        article_url = video.get("article_url")
        article = None
        if article_url:
            article = db.get_article(article_url)

        if not article:
            import time
            from datetime import datetime
            article = {
                "url": article_url or f"retry://job/{job_id}/{int(time.time())}",
                "title": video.get("title", "Retried Security Report"),
                "source": "Manual Re-initiate",
                "category": "Offensive Cybersecurity",
                "summary": video.get("script") or video.get("title") or "Retried job execution",
                "published_at": datetime.utcnow().isoformat(),
                "discovered_at": datetime.utcnow().isoformat(),
                "status": "processing"
            }

        db.log("INFO", "Pipeline", f"Re-initiating production for failed Job #{job_id} ('{article['title'][:50]}')...")
        return self.process_article(article, bypass_daily_cap=True, existing_job_id=job_id)

    def publish_video_to_platform(self, job_id: int, platform: str = "all", immediate: bool = True) -> Dict[str, Any]:
        """
        Manually publishes an existing video to a specific platform (or all platforms)
        IMMEDIATELY without fixed schedule times.
        platform: 'youtube' | 'instagram' | 'facebook' | 'all'
        """
        from config import VIDEOS_DIR
        video = db.get_video(job_id)
        if not video:
            return {"status": "error", "message": f"Job #{job_id} not found."}

        # Determine video files with auto-restoration from Cloud Storage if deleted
        video_path = video.get("video_path")
        if not video_path or not os.path.exists(video_path):
            video_path = str(VIDEOS_DIR / f"short_{job_id}.mp4")

        ig_video_path = video.get("ig_video_path") or str(VIDEOS_DIR / f"short_instagram_{job_id}.mp4")

        # Auto-restore video from Telegram / Cloud Storage if file was previously cleaned up
        storage_url = video.get("storage_url")
        ig_storage_url = video.get("ig_storage_url") or storage_url

        if not os.path.exists(video_path) and storage_url and storage_url.startswith("http"):
            db.log("INFO", "Pipeline", f"Restoring short_{job_id}.mp4 from Cloud Storage ({storage_url[:50]}...) for retry...")
            try:
                import requests
                r = requests.get(storage_url, stream=True, timeout=120)
                if r.status_code == 200:
                    with open(video_path, "wb") as f:
                        for chunk in r.iter_content(chunk_size=65536):
                            f.write(chunk)
                    db.log("INFO", "Pipeline", f"Restored short_{job_id}.mp4 ({os.path.getsize(video_path)} bytes) from Cloud Storage.")
            except Exception as dl_err:
                db.log("WARNING", "Pipeline", f"Could not restore short_{job_id}.mp4 from storage: {dl_err}")

        if not os.path.exists(ig_video_path) and ig_storage_url and ig_storage_url.startswith("http") and ig_storage_url != storage_url:
            db.log("INFO", "Pipeline", f"Restoring short_instagram_{job_id}.mp4 from Cloud Storage for retry...")
            try:
                import requests
                r = requests.get(ig_storage_url, stream=True, timeout=120)
                if r.status_code == 200:
                    with open(ig_video_path, "wb") as f:
                        for chunk in r.iter_content(chunk_size=65536):
                            f.write(chunk)
                    db.log("INFO", "Pipeline", f"Restored short_instagram_{job_id}.mp4 from Cloud Storage.")
            except Exception as dl_err:
                db.log("WARNING", "Pipeline", f"Could not restore short_instagram_{job_id}.mp4 from storage: {dl_err}")

        if not os.path.exists(ig_video_path):
            ig_video_path = video_path

        if not os.path.exists(video_path):
            return {
                "status": "error",
                "message": f"Rendered video short_{job_id}.mp4 not found on server or cloud storage. Click 'Re-initiate' to rebuild it."
            }

        video_title = video.get("title") or "The Spy Cyber Security Report"
        script_text = video.get("script") or ""
        src_type = video.get("source_type") or "article"
        is_podcast = (src_type == "podcast")
        default_tags = ["podcast", "shorts", "ai", "tech", "thespy"] if is_podcast else ["thespy", "cybersecurity", "shorts", "tech", "ai", "hacking"]
        extra_hash = "#Podcast #Shorts #AI #Tech #Reels" if is_podcast else "#TheSpy #Shorts #CyberSecurity #Tech #AI #EthicalHacking"
        description = f"{script_text}\n\n{extra_hash}"
        tags = default_tags
        hindi_caption = f"🚨 {video_title}\n\n{script_text[:350]}...\n\n{extra_hash}"

        results: Dict[str, Any] = {}
        target = platform.lower().strip()
        need_meta = target in ("instagram", "facebook", "all", "both")

        # Ensure cloud storage URL exists when Meta Graph API (IG/FB) is requested
        storage_url = video.get("storage_url")
        ig_storage_url = video.get("ig_storage_url") or storage_url
        if need_meta:
            if not storage_url or not str(storage_url).startswith("http"):
                db.log("INFO", "Pipeline", f"Uploading short_{job_id}.mp4 to cloud storage for Meta Graph API...")
                storage_url = storage_uploader.upload_video(video_path, video_title, "Podcast" if is_podcast else "Cybersecurity")
                if storage_url:
                    db.update_video(job_id, storage_url=storage_url)
                    if not ig_storage_url or not str(ig_storage_url).startswith("http"):
                        ig_storage_url = storage_url

            if ig_video_path != video_path and os.path.exists(ig_video_path) and (not ig_storage_url or ig_storage_url == storage_url):
                db.log("INFO", "Pipeline", f"Uploading Hinglish/IG edition for Job #{job_id} to cloud storage...")
                uploaded_ig = storage_uploader.upload_video(ig_video_path, f"{video_title} (Hinglish)", "Podcast" if is_podcast else "Cybersecurity")
                if uploaded_ig:
                    ig_storage_url = uploaded_ig
                    db.update_video(job_id, ig_storage_url=ig_storage_url)

        thumb_path = video.get("thumbnail_path")
        thumb_url = video.get("thumbnail_url")
        if not thumb_path or not os.path.exists(thumb_path):
            thumb_path, thumb_url = self._create_and_store_thumbnail(
                job_id=job_id,
                video_path=video_path,
                title=video_title,
                category="Podcast" if is_podcast else "Tech",
                hook=video.get("hook") or "",
                style_id="orion_billboard" if is_podcast else style_rotator.get_video_style(),
                source_type=src_type,
                upload_cloud=need_meta,
            )
        elif need_meta and (not thumb_url or not str(thumb_url).startswith("http")):
            thumb_url = storage_uploader.upload_image(thumb_path, caption=f"🖼️ Cover Thumbnail: {video_title}")
            if thumb_url:
                db.update_video(job_id, thumbnail_url=thumb_url)

        already_yt = str(video.get("youtube_url") or "")
        already_ig = str(video.get("instagram_url") or "")
        already_fb = str(video.get("facebook_url") or "")

        # 1. YouTube
        if target in ("youtube", "all", "both"):
            if target in ("all", "both") and already_yt.startswith("http"):
                results["youtube"] = already_yt
            else:
                db.log("INFO", "Pipeline", f"Manual immediate upload: Job #{job_id} -> YouTube Shorts...")
                yt_res = youtube_uploader.upload_short(
                    video_path, video_title, description, tags, immediate=immediate, thumbnail_path=thumb_path
                )
                if yt_res and yt_res.get("url"):
                    yt_url = yt_res["url"]
                    db.update_video(job_id, youtube_id=yt_res.get("id"), youtube_url=yt_url)
                    results["youtube"] = yt_url
                else:
                    results["youtube"] = "Failed (check YouTube credentials or logs)"

        # 2. Instagram
        if target in ("instagram", "all", "both"):
            if target in ("all", "both") and already_ig.startswith("http"):
                results["instagram"] = already_ig
            else:
                db.log("INFO", "Pipeline", f"Manual immediate upload: Job #{job_id} -> Instagram Reels...")
                ig_res = instagram_uploader.post_reel(
                    ig_video_path, ig_storage_url or "", video_title, hindi_caption,
                    immediate=immediate, thumbnail_path=thumb_path, thumbnail_url=thumb_url
                )
                if ig_res:
                    db.update_video(job_id, instagram_url=ig_res)
                    results["instagram"] = ig_res
                else:
                    results["instagram"] = "Failed (check Instagram credentials or logs)"

        # 3. Facebook
        if target in ("facebook", "all", "both"):
            if target in ("all", "both") and already_fb.startswith("http"):
                results["facebook"] = already_fb
            else:
                db.log("INFO", "Pipeline", f"Manual immediate upload: Job #{job_id} -> Facebook Page Reels...")
                fb_res = facebook_uploader.post_video_reel(
                    ig_video_path, ig_storage_url or "", video_title, hindi_caption,
                    immediate=immediate, thumbnail_path=thumb_path
                )
                if fb_res:
                    db.update_video(job_id, facebook_url=fb_res)
                    results["facebook"] = fb_res
                else:
                    results["facebook"] = "Failed (check Facebook credentials or logs)"

        # Update completion state and only clean up local MP4s if cloud backup URL exists and all enabled platforms succeeded
        latest_video = db.get_video(job_id) or {}
        yt_done = str(latest_video.get("youtube_url") or "").startswith("http")
        ig_done = str(latest_video.get("instagram_url") or "").startswith("http") or not config.INSTAGRAM_AUTO_POST
        fb_done = str(latest_video.get("facebook_url") or "").startswith("http") or not config.FACEBOOK_AUTO_POST
        has_cloud_backup = str(latest_video.get("storage_url") or "").startswith("http")

        if yt_done and ig_done and fb_done:
            db.update_video(job_id, status="completed")
            if latest_video.get("article_url"):
                db.update_article_status(latest_video["article_url"], "completed")
            if has_cloud_backup:
                db.log("INFO", "Pipeline", f"All platforms now published for Job #{job_id}. Cleaning up local MP4 files to preserve VPS space (Telegram Cloud backup preserved).")
                try:
                    if video_path and os.path.exists(video_path):
                        os.remove(video_path)
                    if ig_video_path and ig_video_path != video_path and os.path.exists(ig_video_path):
                        os.remove(ig_video_path)
                except Exception as ce:
                    db.log("WARNING", "Pipeline", f"Cleanup note: {ce}")

        any_ok = any(isinstance(v, str) and v.startswith("http") for v in results.values())
        all_ok = bool(results) and all(isinstance(v, str) and v.startswith("http") for v in results.values())
        db.log("INFO", "Pipeline", f"Manual publish finished for Job #{job_id}: {results}")
        return {
            "status": "success" if all_ok else ("partial" if any_ok else "error"),
            "job_id": job_id,
            "platform": target,
            "results": results,
            "video": db.get_video(job_id),
            "message": (
                f"Published Job #{job_id} to {target.upper()}!"
                if all_ok
                else f"Manual publish completed with issues for Job #{job_id}: {results}"
            ),
        }

pipeline = PipelineOrchestrator()

