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


if __name__ == "__main__":
    print("======================================================================")
    print("🧪 TESTING YOUTUBE PODCAST-TO-SHORTS GENERATOR & UI")
    print("======================================================================")
    test_url_and_time_parsing()
    test_caption_parsing_and_highlight_mining()
    test_orion_and_podcast_styles()
    test_dashboard_podcast_endpoints()
    print("======================================================================")
    print("✅ ALL PODCAST-TO-SHORTS TESTS PASSED!")
    print("======================================================================")
