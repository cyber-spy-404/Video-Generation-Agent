import sys
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from modules.podcast_extractor import podcast_extractor
from modules.scriptwriter import scriptwriter
from modules.style_rotator import style_rotator
from modules.orion_styles import ORION_STYLE_CATALOG, is_orion_style, get_orion_spec, orion_renderer, _load_font, _extract_key_beats
from modules.video_compositor import video_compositor


def test_url_and_time_parsing():
    print("[1] Testing YouTube URL & timestamp parsing...")
    assert podcast_extractor.extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert podcast_extractor.extract_video_id("https://youtu.be/dQw4w9WgXcQ?t=120") == "dQw4w9WgXcQ"
    assert podcast_extractor.extract_video_id("https://www.youtube.com/live/dQw4w9WgXcQ?feature=share") == "dQw4w9WgXcQ"
    assert podcast_extractor.extract_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert podcast_extractor.extract_video_id("https://example.com/not-youtube") is None
    assert podcast_extractor.is_youtube_url("https://youtu.be/dQw4w9WgXcQ") is True
    assert podcast_extractor.is_youtube_url("not a url") is False

    assert podcast_extractor.parse_timestamp("02:30") == 150.0
    assert podcast_extractor.parse_timestamp("01:02:03") == 3723.0
    assert podcast_extractor.parse_time_range("12:30-18:45") == (750.0, 1125.0)
    assert podcast_extractor.format_timestamp(750) == "12:30"
    assert podcast_extractor.format_timestamp(3723) == "01:02:03"
    assert podcast_extractor.extract_start_seconds("https://youtu.be/w-9tTQZm1Zk?t=986") == 986.0
    assert podcast_extractor.extract_start_seconds("https://www.youtube.com/watch?v=w-9tTQZm1Zk&t=16m26s") == 986.0
    assert podcast_extractor.extract_start_seconds("https://youtu.be/w-9tTQZm1Zk#t=1h2m3s") == 3723.0
    assert podcast_extractor.extract_start_seconds("https://youtu.be/w-9tTQZm1Zk") is None
    print("[+] URL & timestamp parsing passed!")


def test_caption_parsing_and_highlight_mining():
    print("[2] Testing WebVTT/JSON3 parsing & highlight mining...")
    sample_vtt = """WEBVTT

00:00:01.000 --> 00:00:05.000
<c>Most</c> founders make a secret mistake with AI agents.

00:00:05.000 --> 00:00:12.000
Most founders make a secret mistake with AI agents. They ignore security guardrails.

00:00:12.500 --> 00:00:26.000
Hackers can inject prompts and steal millions of user records in seconds without a password.

00:00:27.000 --> 00:00:48.000
The truth is you need strict tool sandboxing and audit logs before shipping to production.
"""
    segs = podcast_extractor._parse_vtt_text(sample_vtt)
    assert len(segs) >= 3, f"Expected >= 3 deduplicated VTT segments, got {len(segs)}"
    assert "They ignore security guardrails." in segs[1]["text"]

    sample_json3 = '{"events":[{"tStartMs":1000,"dDurationMs":3000,"segs":[{"utf8":"First AI agent insight."}]},{"tStartMs":4500,"dDurationMs":3500,"segs":[{"utf8":"Why security matters."}]}]}'
    j_segs = podcast_extractor._parse_json3_text(sample_json3)
    assert len(j_segs) == 2 and j_segs[0]["start"] == 1.0

    fake_podcast = {
        "video_id": "dQw4w9WgXcQ",
        "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "title": "AI Security & Future of Autonomous Agents Podcast",
        "channel": "Tech Insider Podcast",
        "duration": 1800.0,
        "duration_str": "30:00",
        "description": "Deep dive into AI agents and cybersecurity.",
        "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        "chapters": [{"title": "AI Agent Security Mistake", "start": 0.0, "end": 120.0}],
        "segments": segs,
        "transcript_source": "youtube_subtitles (en/vtt)",
        "tags": ["ai", "podcast"]
    }
    highlights = podcast_extractor._mine_highlights_procedural(fake_podcast, clip_count=2, focus_topic="security")
    assert len(highlights) >= 1
    assert highlights[0]["start_mmss"]
    assert highlights[0]["virality_score"] >= 65
    print(f"[+] Highlight mining passed ({len(highlights)} highlight(s) extracted)!")

    # Test scriptwriter podcast adaptation + Hinglish MadhurNeural adaptation
    print("[3] Testing Podcast Scriptwriter & Hinglish Adaptation...")
    en_script = scriptwriter.generate_podcast_short_script(highlights[0], fake_podcast, job_id=999)
    assert en_script.get("script") and len(en_script["script"]) > 30
    hi_script = scriptwriter.generate_hindi_hinglish_script(
        en_script,
        {
            "title": highlights[0]["title"],
            "source_type": "podcast",
            "podcast_channel": fake_podcast["channel"],
            "category": highlights[0]["category"],
            "summary": highlights[0]["key_takeaway"]
        },
        job_id=999
    )
    assert hi_script.get("hindi_speech") and hi_script.get("hinglish_subtitles")
    print("[+] Podcast Scriptwriter & Hinglish Adaptation passed!")

    # Test speaker extraction + word timing slice
    persons = podcast_extractor.extract_speakers(
        "The AI Future Podcast ft. Sam Altman & Lex Fridman",
        "Lex Fridman",
        "Guest: Sam Altman discusses AGI."
    )
    assert "Lex Fridman" in persons and any("Sam Altman" in p for p in persons), f"Unexpected persons: {persons}"
    sliced = podcast_extractor.build_word_timings_from_segments(segs, 5.0, 35.0, 30.0)
    assert len(sliced) > 0 and sliced[0]["start"] >= 0.0
    for idx in range(len(sliced) - 1):
        assert sliced[idx]["end"] <= sliced[idx + 1]["start"], f"Overlapping words at {idx}: {sliced[idx]} vs {sliced[idx + 1]}"
    print(f"[+] Speaker extraction ({persons}) & non-overlapping segment word slicing ({len(sliced)} words) passed!")

    from PIL import Image
    from modules.speaker_tracker import speaker_tracker
    img_a = Image.new("RGB", (160, 90), (10, 10, 15))
    img_b = Image.new("RGB", (160, 90), (10, 10, 15))
    for y in range(20, 55):
        for x in range(115, 140):
            img_a.putpixel((x, y), (200, 140, 110))
            img_b.putpixel((x, y), (225, 155, 120))
    sal = speaker_tracker._analyze_frame_salience(img_a)
    mot, _ = speaker_tracker._analyze_motion_bins(img_a, img_b)
    assert sum(sal[10:15]) > sum(sal[1:6]), "Right-side speaker salience not detected!"
    assert sum(mot[10:15]) > sum(mot[1:6]), "Right-side speaker motion not detected!"
    print("[+] SpeakerTracker active-character salience & motion detection passed!")


def test_orion_and_podcast_styles():
    print("[3B] Testing 5 OrionEdits Styles, 11 Theme Presets & Podcast HUD...")
    assert len(ORION_STYLE_CATALOG) == 5
    for spec in ORION_STYLE_CATALOG:
        sid = spec["id"]
        assert is_orion_style(sid) is True
        resolved = get_orion_spec(sid)
        ass_file = orion_renderer.generate_orion_ass_subtitles(
            [{"word": "Suno", "start": 0.0, "end": 0.4}, {"word": "Podcast", "start": 0.4, "end": 0.9}],
            job_id=998,
            style_id=sid
        )
        assert Path(ass_file).exists()
        Path(ass_file).unlink(missing_ok=True)

        fonts = {
            "giant": _load_font(resolved["font"], 120),
            "big": _load_font(resolved["font"], 80),
            "med": _load_font(resolved["font"], 48),
            "thin": _load_font("SansBold.ttf", 36),
            "sm": _load_font("SansBold.ttf", 26),
            "xs": _load_font("SansBold.ttf", 20),
        }
        beats = _extract_key_beats([{"word": "Secret", "start": 0.0, "end": 0.8}], "Secret Podcast", 10.0)
        pal = resolved["palette"]
        if sid == "orion_billboard":
            frame = orion_renderer._draw_billboard_frame(0.5, beats[0], pal, "Lex & Sam", fonts)
        elif sid == "orion_layercut":
            frame = orion_renderer._draw_layercut_frame(0.5, beats[0], pal, "Lex & Sam", fonts)
        elif sid == "orion_spiral":
            frame = orion_renderer._draw_spiral_frame(0.5, beats[0], pal, "Lex & Sam", fonts)
        elif sid == "orion_wine":
            frame = orion_renderer._draw_wine_frame(0.5, 10.0, beats[0], pal, "Lex & Sam", fonts)
        else:
            frame = orion_renderer._draw_aurora_frame(0.5, beats[0], pal, "Lex & Sam", fonts)
        assert frame.size == (1080, 1920)

    presets = style_rotator.list_presets()
    assert len(presets) >= 11
    chosen = style_rotator.get_style_for_job(1, style_id="alex_cyberx_lavender")
    assert chosen["voice"] == "hi-IN-MadhurNeural"

    card = video_compositor.create_headline_card("AI Future #Shorts", "Podcast", 998, persons_label="Lex Fridman & Sam Altman")
    hud = video_compositor.create_podcast_hud_overlay(998, persons_label="Lex Fridman & Sam Altman")
    assert Path(card).exists() and Path(hud).exists()
    Path(card).unlink(missing_ok=True)
    Path(hud).unlink(missing_ok=True)
    print("[+] All 5 OrionEdits styles, 11 theme presets, and Podcast HUD passed!")


def test_dashboard_podcast_endpoints():
    print("[4] Testing Dashboard UI & Podcast API endpoints...")
    try:
        from fastapi.testclient import TestClient
        from modules.dashboard import app
    except Exception as import_err:
        print(f"[!] FastAPI TestClient skipped in this Python runtime ({import_err}); running Jinja2 template check instead...")
        from jinja2 import Environment, FileSystemLoader
        env = Environment(loader=FileSystemLoader(str(BASE_DIR / "web" / "templates")))
        html = env.get_template("index.html").render(
            stats={"total_articles": 0, "total_videos": 0, "total_published": 0, "active_jobs": 0},
            videos=[],
            logs=[],
            sheet_url="#",
            state={
                "paused": False,
                "completed_today": 0,
                "max_videos_per_day": 2,
                "has_ai": False,
                "has_cyber": False,
                "schedule": {
                    "youtube_countdown": "00:00:00",
                    "next_youtube_slot_utc": "15:00 UTC",
                    "instagram_countdown": "00:00:00",
                    "next_instagram_slot_ist": "13:00 IST",
                },
            },
        )
        for dom_id in [
            "podcast-panel", "podcast-form", "input-podcast-url",
            "btn-analyze-podcast", "btn-create-podcast", "select-podcast-clips",
            "select-podcast-language", "select-podcast-style", "select-podcast-audio-mode",
            "select-podcast-theme", "input-podcast-persons",
            "orion_billboard", "orion_layercut", "orion_spiral", "orion_wine", "orion_aurora",
            "split_cyber_pip", "dual_speaker_stack", "floating_pip_3d", "cinema_blur_fill",
            "modal-btn-download", "modal-edition-tabs"
        ]:
            assert dom_id in html, f"Missing DOM ID #{dom_id} in index.html!"
        print("[+] Jinja2 UI verification passed!")
        return

    client = TestClient(app)

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    for dom_id in [
        "podcast-panel",
        "podcast-form",
        "input-podcast-url",
        "btn-paste-podcast",
        "podcast-url-status",
        "btn-analyze-podcast",
        "btn-create-podcast",
        "select-podcast-clips",
        "select-podcast-language",
        "select-podcast-style",
        "podcast-advanced-options",
        "btn-queue-podcast",
        "podcast-queue-box",
        "card-podcast-timer",
        "countdown-podcast",
        "modal-btn-download",
        "modal-edition-tabs"
    ]:
        assert dom_id in html, f"Missing DOM ID #{dom_id} in index.html!"

    # Validation checks
    r_bad_analyze = client.post("/api/podcast/analyze", json={"url": ""})
    assert r_bad_analyze.status_code == 400

    r_bad_url = client.post("/api/podcast/generate", json={"url": "https://example.com/nope"})
    assert r_bad_url.status_code == 400

    # Mocked analyze endpoint
    mock_analysis = {
        "podcast": {
            "video_id": "dQw4w9WgXcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "title": "Sample AI Podcast Episode",
            "channel": "CyberCast",
            "duration": 600,
            "duration_str": "10:00",
            "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
            "chapters_count": 2,
            "segments_count": 10,
            "transcript_source": "youtube_subtitles (en/vtt)"
        },
        "highlights": [
            {
                "clip_index": 1,
                "title": "The Hidden AI Agent Trap #Shorts",
                "start_sec": 30.0,
                "end_sec": 75.0,
                "start_mmss": "00:30",
                "end_mmss": "01:15",
                "virality_score": 95,
                "why_viral": "Strong curiosity hook",
                "category": "Frontier AI",
                "key_takeaway": "AI agents need strict sandboxing.",
                "transcript_excerpt": "Never give an agent unguarded shell access.",
                "hook_en": "Never give an AI agent root access.",
                "hook_hinglish": "Suno, AI agent ko root access dena sabse badi galti hai."
            }
        ]
    }
    with patch("modules.pipeline.pipeline.analyze_youtube_podcast", return_value=mock_analysis) as m_ana:
        r_ok = client.post("/api/podcast/analyze", json={"url": "https://youtu.be/dQw4w9WgXcQ?t=120", "clip_count": 1})
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["status"] == "success"
        assert body["podcast"]["title"] == "Sample AI Podcast Episode"
        assert len(body["highlights"]) == 1
        assert m_ana.call_args.kwargs["start_time"] == "02:00"
        assert m_ana.call_args.kwargs["end_time"] == "02:50"

    with patch("modules.pipeline.pipeline.create_shorts_from_podcast", return_value=[]):
        r_gen = client.post("/api/podcast/generate", json={
            "url": "https://youtu.be/dQw4w9WgXcQ",
            "clip_count": 2,
            "language_mode": "dual",
            "visual_style": "cyber_3d"
        })
        assert r_gen.status_code == 200
        assert r_gen.json()["status"] == "success"

    print("[+] Dashboard UI & Podcast API endpoints passed!")


def test_thumbnail_generation_and_platform_delivery():
    print("[5] Testing 9:16 Cover Thumbnail generation & YT/IG/FB attachment hooks...")
    import tempfile
    from unittest.mock import MagicMock
    from PIL import Image
    from modules.thumbnail_generator import thumbnail_generator
    from modules.youtube_uploader import youtube_uploader
    from modules.instagram_uploader import instagram_uploader
    from modules.facebook_uploader import facebook_uploader

    demo_mp4 = BASE_DIR / "storage" / "videos" / "demo_podcast_w-9tTQZm1Zk.mp4"
    src_video = str(demo_mp4) if demo_mp4.exists() else None

    with tempfile.TemporaryDirectory() as tmpd:
        for idx, style_key in enumerate(["vox_collage", "explainer", "zack_3d", "saas_launch", "dark_cyber", "orion_billboard"], start=1):
            out_jpg = str(Path(tmpd) / f"thumb_test_{idx}.jpg")
            res_path = thumbnail_generator.generate_thumbnail(
                job_id=9900 + idx,
                video_path=src_video if style_key == "orion_billboard" else None,
                title=f"Breaking Test Headline #{idx}: AI Security Architecture",
                category="Frontier AI" if idx % 2 else "Offensive Cybersecurity",
                hook="Look at what happened inside this model",
                style_id=style_key,
                source_type="podcast" if style_key == "orion_billboard" else "article",
                persons_label="Host & Guest" if style_key == "orion_billboard" else "",
                output_path=out_jpg,
            )
            assert res_path and Path(res_path).exists()
            size_bytes = Path(res_path).stat().st_size
            assert 5_000 < size_bytes <= 1_900_000, f"Unexpected thumbnail size {size_bytes}"
            with Image.open(res_path) as im:
                assert im.size == (1080, 1920), f"Expected 1080x1920, got {im.size}"
                assert im.format == "JPEG"

        sample_thumb = str(Path(tmpd) / "thumb_test_6.jpg")

        # Save one persistent preview thumbnail under storage/thumbnails/thumb_9902.jpg if demo mp4 exists
        if src_video:
            real_thumb = thumbnail_generator.generate_thumbnail(
                job_id=9902,
                video_path=src_video,
                title="Why Founders Fail With AI Agents",
                category="Podcast",
                style_id="orion_billboard",
                source_type="podcast",
                persons_label="Host & Guest",
            )
            assert real_thumb and Path(real_thumb).exists()

        # Verify YouTube thumbnails().set(...) is called when thumbnail_path provided
        mock_yt = MagicMock()
        mock_insert = MagicMock()
        mock_insert.next_chunk.return_value = (None, {"id": "ytVid123"})
        mock_yt.videos.return_value.insert.return_value = mock_insert
        with patch.object(youtube_uploader, "enabled", True), \
             patch.object(youtube_uploader, "get_authenticated_service", return_value=mock_yt), \
             patch("modules.youtube_uploader.MediaFileUpload", return_value=MagicMock()):
            yt_res = youtube_uploader.upload_short(
                video_path=sample_thumb,  # mocked MediaFileUpload won't read bytes
                title="Thumb Test Short",
                description="desc",
                tags=["ai"],
                immediate=True,
                thumbnail_path=sample_thumb,
            )
            assert yt_res and yt_res["id"] == "ytVid123"
            mock_yt.thumbnails.return_value.set.assert_called_once()

        # Verify Instagram Graph API includes cover_url when thumbnail_url passed
        mock_resp_init = MagicMock(status_code=200)
        mock_resp_init.json.return_value = {"id": "igCont1", "uri": "https://rupload.facebook.com/x"}
        mock_resp_pub = MagicMock(status_code=200)
        mock_resp_pub.json.return_value = {"id": "igPost1"}
        with patch.object(instagram_uploader, "account_id", "12345"), \
             patch.object(instagram_uploader, "access_token", "tok123"), \
             patch("modules.instagram_uploader.requests.post", side_effect=[mock_resp_init, MagicMock(status_code=200), mock_resp_pub]) as m_ig_post:
            ig_res = instagram_uploader.post_reel_via_graph_api(
                public_video_url="https://example.com/v.mp4",
                caption="cap",
                thumbnail_url="https://example.com/cover.jpg",
            )
            # Note post_reel_via_graph_api polls GET status before publish POST; check first POST data payload
            first_payload = m_ig_post.call_args_list[0].kwargs["data"]
            assert first_payload.get("cover_url") == "https://example.com/cover.jpg"

        # Verify Facebook _attach_thumbnail posts to /{video_id}/thumbnails
        mock_fb_post = MagicMock(status_code=200)
        with patch("modules.facebook_uploader.requests.post", return_value=mock_fb_post) as m_fb_post:
            ok_fb = facebook_uploader._attach_thumbnail("fbVid99", sample_thumb, "fb_tok")
            assert ok_fb is True
            assert "/fbVid99/thumbnails" in m_fb_post.call_args.args[0]
            assert m_fb_post.call_args.kwargs["data"]["is_preferred"] == "true"

    print("[+] 9:16 Cover Thumbnail generation & YT/IG/FB delivery hooks passed!")


def test_podcast_2x_schedule_and_queue_isolation():
    print("[6] Testing 2x/day Podcast schedule (10:30/17:30 IST), queue API & DB cap isolation...")
    from fastapi.testclient import TestClient
    from modules.timing_manager import TimingManager
    from modules.database import db
    from modules.dashboard import app
    from modules.pipeline import pipeline

    tm = TimingManager()
    summary = tm.get_status_summary()
    assert summary["podcast_best_times_ist"] == ["10:30", "17:30"]
    assert "IST" in summary["next_podcast_slot_ist"]

    # DB isolation check: insert temporary news + podcast rows and verify counts are strictly isolated
    today_prefix = tm.now_ist().strftime("%Y-%m-%d")
    base_news_cnt = db.get_completed_videos_count_today(today_prefix)
    base_pod_cnt = db.get_completed_podcast_shorts_count_today(today_prefix)

    pod_job = db.create_video_job(title="Isolation Podcast Short", article_url="podcast://isoTestVid99/1/99999")
    news_job = db.create_video_job(title="Isolation News Short", article_url="https://example.com/iso-news-99")
    q_id = None
    try:
        db.update_video(pod_job, source_type="podcast", podcast_url="https://youtu.be/isoTestVid99", status="completed")
        db.update_video(news_job, source_type="article", status="completed")

        assert db.get_completed_podcast_shorts_count_today(today_prefix) == base_pod_cnt + 1
        assert db.get_completed_videos_count_today(today_prefix) == base_news_cnt + 1
        assert db.has_processed_podcast_video("isoTestVid99") is True

        # Queue API CRUD check
        client = TestClient(app)
        r_add = client.post("/api/podcast/queue", json={"url": "https://youtu.be/w-9tTQZm1Zk?t=120", "title": "Queued Test Podcast"})
        assert r_add.status_code == 200
        q_id = r_add.json()["item_id"]

        r_list = client.get("/api/podcast/queue")
        assert r_list.status_code == 200
        assert any(it["id"] == q_id for it in r_list.json()["items"])

        r_state = client.get("/api/system-state")
        assert r_state.status_code == 200
        assert "podcast_today" in r_state.json()
        assert "max_podcast_shorts_per_day" in r_state.json()

        r_del = client.delete(f"/api/podcast/queue/{q_id}")
        assert r_del.status_code == 200
        q_id = None

        # Verify run_podcast_cycle uses RSS candidate when queue empty
        with patch("modules.researcher.researcher.fetch_podcast_candidates", return_value=[{
            "video_id": "freshRss123",
            "url": "https://www.youtube.com/watch?v=freshRss123",
            "title": "Fresh RSS Episode",
            "channel": "Lex Fridman Podcast",
        }]), \
             patch.object(db, "get_next_queued_podcast", return_value=None), \
             patch.object(db, "get_completed_podcast_shorts_count_today", return_value=0), \
             patch.object(db, "has_processed_podcast_video", return_value=False), \
             patch.object(pipeline, "create_shorts_from_podcast", return_value=[{"id": 1}]) as m_create:
            produced = pipeline.run_podcast_cycle(limit=1)
            assert produced == 1
            assert m_create.call_args.kwargs["auto_publish"] is True
            assert m_create.call_args.kwargs["youtube_url"] == "https://www.youtube.com/watch?v=freshRss123"
    finally:
        if q_id:
            db.delete_podcast_queue_item(q_id)
        db.delete_video(pod_job)
        db.delete_video(news_job)

    print("[+] 2x/day Podcast schedule, queue API & DB cap isolation passed!")


def test_manual_podcast_publish_flow():
    print("[7] Testing manual Podcast Short publish API (YouTube, Facebook, Instagram, status completion)...")
    import tempfile
    from unittest.mock import MagicMock
    from fastapi.testclient import TestClient
    from modules.database import db
    from modules.dashboard import app
    from modules.youtube_uploader import youtube_uploader
    from modules.instagram_uploader import instagram_uploader
    from modules.facebook_uploader import facebook_uploader
    from modules.storage_uploader import storage_uploader
    from modules.thumbnail_generator import thumbnail_generator

    pod_job = db.create_video_job(title="Manual Share Podcast Short", article_url="podcast://manualTest/1/99998")
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf_vid, \
         tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf_img:
        tf_vid.write(b"fake_mp4_bytes")
        tf_img.write(b"fake_jpg_bytes")
        vid_path = tf_vid.name
        img_path = tf_img.name

    try:
        db.update_video(pod_job, source_type="podcast", status="rendered", video_path=vid_path, ig_video_path=vid_path, thumbnail_path=img_path)
        client = TestClient(app)

        # Even if auto_post flags are False, immediate manual share must proceed
        with patch.object(youtube_uploader, "enabled", False), \
             patch.object(instagram_uploader, "enabled", False), \
             patch.object(facebook_uploader, "enabled", False), \
             patch.object(storage_uploader, "upload_video") as m_st_vid, \
             patch.object(storage_uploader, "upload_image", return_value="https://example.com/t.jpg"), \
             patch.object(youtube_uploader, "upload_short", return_value={"id": "ytMan1", "url": "https://youtube.com/shorts/ytMan1"}), \
             patch.object(facebook_uploader, "post_video_reel", return_value="https://www.facebook.com/watch/?v=fbMan1"), \
             patch.object(instagram_uploader, "post_reel", return_value="https://www.instagram.com/reel/igMan1/"), \
             patch.object(thumbnail_generator, "generate_thumbnail", return_value=img_path):
            # 1) YouTube-only manual publish must NOT wait on storage_uploader.upload_video
            r_yt = client.post(f"/api/video/{pod_job}/publish/youtube")
            assert r_yt.status_code == 200
            assert r_yt.json()["results"]["youtube"] == "https://youtube.com/shorts/ytMan1"
            assert m_st_vid.call_count == 0

            # 2) Facebook manual publish
            m_st_vid.return_value = "https://example.com/v.mp4"
            r_fb = client.post(f"/api/video/{pod_job}/publish/facebook")
            assert r_fb.status_code == 200
            assert r_fb.json()["results"]["facebook"] == "https://www.facebook.com/watch/?v=fbMan1"

            # 3) All remaining -> completes IG and marks DB status = completed
            r_all = client.post(f"/api/video/{pod_job}/publish/all")
            assert r_all.status_code == 200
            body_all = r_all.json()
            assert body_all["video"]["status"] == "completed"
            assert body_all["results"]["instagram"] == "https://www.instagram.com/reel/igMan1/"

        html = client.get("/").text
        for dom_id in ("btn-manual-youtube", "btn-manual-instagram", "btn-manual-facebook", "btn-manual-all", "modal-publish-status", "badge-yt-cookies", "input-podcast-cookies", "btn-save-podcast-cookies"):
            assert dom_id in html, f"Missing DOM ID #{dom_id}"

        # Verify YouTube cookies API + fail-fast bot-check error
        import config as _cfg
        r_bad_cookie = client.post("/api/podcast/cookies", json={"cookies_text": "not valid"})
        assert r_bad_cookie.status_code == 400
        with tempfile.TemporaryDirectory() as cdir:
            with patch.object(_cfg, "STORAGE_DIR", Path(cdir)), \
                 patch.object(_cfg, "BASE_DIR", Path(cdir)), \
                 patch.object(_cfg, "YOUTUBE_COOKIES_FILE", "youtube_cookies.txt"):
                sample_netscape = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tCONSENT\tYES+1\n"
                r_save = client.post("/api/podcast/cookies", json={"cookies_text": sample_netscape})
                assert r_save.status_code == 200 and r_save.json()["configured"] is True and r_save.json()["signed_in"] is False
                signed_netscape = sample_netscape + ".youtube.com\tTRUE\t/\tTRUE\t2147483647\tSAPISID\tdummy\n"
                r_save2 = client.post("/api/podcast/cookies", json={"cookies_text": signed_netscape})
                assert r_save2.status_code == 200 and r_save2.json()["signed_in"] is True
                assert podcast_extractor._ydl_cookie_opts().get("cookiefile")
                assert "node" in podcast_extractor._ydl_common_opts().get("js_runtimes", {})
                r_del = client.delete("/api/podcast/cookies")
                assert r_del.status_code == 200 and r_del.json()["configured"] is False

        # Verify download_raw_segment falls back cleanly to local trim when download_ranges crashes (-11)
        class _FakeYDL:
            calls = 0
            def __init__(self, opts):
                self.opts = opts
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def download(self, urls):
                _FakeYDL.calls += 1
                if "download_ranges" in self.opts:
                    raise RuntimeError("ERROR: ffmpeg exited with code -11")
                full_p = Path(self.opts["outtmpl"].replace("%(ext)s", "mp4"))
                full_p.write_bytes(b"0" * 15000)

        def _fake_trim(cmd, **kw):
            Path(cmd[-1]).write_bytes(b"1" * 15000)
            return MagicMock(returncode=0)

        with patch("yt_dlp.YoutubeDL", _FakeYDL), \
             patch("modules.podcast_extractor.subprocess.run", side_effect=_fake_trim):
            seg_out = podcast_extractor.download_raw_segment("https://www.youtube.com/watch?v=sNJl3kSHZoc", 32.0, 77.0, job_id=9876, with_audio=True)
            assert seg_out and Path(seg_out).exists()
            assert _FakeYDL.calls == 2
            Path(seg_out).unlink()
    finally:
        db.delete_video(pod_job)
        for p in (vid_path, img_path):
            if Path(p).exists():
                Path(p).unlink()

    print("[+] Manual Podcast Short publish API (YouTube, Facebook, Instagram) passed!")


if __name__ == "__main__":
    print("======================================================================")
    print("🧪 TESTING YOUTUBE PODCAST-TO-SHORTS GENERATOR & UI")
    print("======================================================================")
    test_url_and_time_parsing()
    test_caption_parsing_and_highlight_mining()
    test_orion_and_podcast_styles()
    test_dashboard_podcast_endpoints()
    test_thumbnail_generation_and_platform_delivery()
    test_podcast_2x_schedule_and_queue_isolation()
    test_manual_podcast_publish_flow()
    print("======================================================================")
    print("✅ ALL PODCAST-TO-SHORTS & THUMBNAIL TESTS PASSED!")
    print("======================================================================")
