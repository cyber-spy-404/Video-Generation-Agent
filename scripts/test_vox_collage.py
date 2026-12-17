import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import config
from modules.style_rotator import (
    style_rotator,
    STYLE_PRESETS,
    VOX_COLLAGE_PRESETS,
    EXPLAINER_PRESETS,
    ZACK_3D_PRESETS,
    SAAS_LAUNCH_PRESETS,
)
from modules.style_analyzer import style_analyzer, LEARNED_STYLES_FILE, STYLES_DIR
from modules.quality_inspector import quality_inspector
from modules.render_utils import get_render_fps
from modules.sfx_engine import vox_sfx_engine
from modules.voice_engine import (
    voice_engine,
    SENTENCE_TONES,
    MALE_VOCAL_MASTER_FILTER,
    convert_numbers_to_english_speech,
    apply_spoken_phonetics,
    is_hinglish_text,
    resolve_pacing_profile,
)
from modules.vox_collage_generator import (
    build_vox_storyboard,
    render_vox_collage_frame,
)
from modules.explainer_generator import (
    build_explainer_storyboard,
    render_explainer_frame,
)
from modules.zack_3d_generator import (
    build_zack_storyboard,
    render_zack_3d_frame,
)
from modules.saas_launch_generator import (
    build_saas_storyboard,
    render_saas_launch_frame,
)
from modules.database import Database
from modules.subtitles import subtitle_engine
from modules.video_compositor import video_compositor
from modules.scriptwriter import scriptwriter


def run_tests():
    print("======================================================================")
    print("🎨 DIAGNOSTIC: GLOBAL VOX COLLAGE VIDEO STYLE SUITE")
    print("======================================================================")

    # 1. Default global video style must be daily_alternating (Video 1 = vox_collage, Video 2 = explainer)
    assert config.VIDEO_STYLE == "daily_alternating", f"Expected config.VIDEO_STYLE='daily_alternating', got {config.VIDEO_STYLE}"
    assert style_rotator.get_video_style() == "daily_alternating"

    import gc
    import shutil
    import tempfile
    tmp_dir = Path(tempfile.mkdtemp(prefix="test_daily_slot_"))
    try:
        tmp_db = Database.__new__(Database)
        tmp_db.db_path = tmp_dir / "slot_test.db"
        tmp_db._init_db()
        j1 = tmp_db.create_video_job("First Daily Video", None)
        j2 = tmp_db.create_video_job("Second Daily Video", None)
        assert tmp_db.get_daily_video_slot(j1) == 0
        assert tmp_db.get_daily_video_slot(j2) == 1
        tmp_db.update_video(j2, status="failed")
        j3 = tmp_db.create_video_job("Replacement Second Video", None)
        j4 = tmp_db.create_video_job("Third Daily Video", None)
        assert tmp_db.get_daily_video_slot(j3) == 1, "Failed job must not consume daily alternating slot"
        assert tmp_db.get_daily_video_slot(j4) == 2
        del tmp_db
        gc.collect()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    print("[1] Global VIDEO_STYLE=daily_alternating & daily SQLite slot parity verified")

    # 2. Style rotator: 4-style daily alternation (vox_collage -> explainer -> zack_3d -> saas_launch) + explicit toggles
    assert get_render_fps() == 30
    assert style_rotator.get_style_for_job(1, daily_slot=0)["visual_style"] == "vox_collage"
    assert style_rotator.get_style_for_job(2, daily_slot=1)["visual_style"] == "explainer"
    assert style_rotator.get_style_for_job(3, daily_slot=2)["visual_style"] == "zack_3d"
    assert style_rotator.get_style_for_job(4, daily_slot=3)["visual_style"] == "saas_launch"
    assert style_rotator.get_style_for_job(5, daily_slot=4)["visual_style"] == "vox_collage"

    for mode_name in ("vox_collage", "explainer", "zack_3d", "saas_launch", "dark_cyber"):
        style_rotator.set_video_style(mode_name)
        for jid in range(1, 5):
            st = style_rotator.get_style_for_job(jid)
            assert st["visual_style"] == mode_name, f"Job #{jid} expected {mode_name}, got {st['visual_style']}"
            assert Path(st["font_path"]).exists(), f"Font path missing: {st['font_path']}"
    style_rotator.set_video_style("daily_alternating")
    assert style_rotator.get_video_style() == "daily_alternating"
    print("[2] 4-style daily rotation (Vox -> Explainer -> Zack 3D -> SaaS Launch) & 30 FPS verified")

    # 3. Topic routing in ScriptWriter
    empire_art = {
        "url": "custom://prompt/test_empire",
        "title": "how the Empire State Building went up in 410 days",
        "source": "Custom Owner Prompt",
        "category": "General Documentary",
        "summary": "Building the 102-story tower in 410 days",
    }
    assert scriptwriter._classify_topic(empire_art) == "explainer"
    fallback_en = scriptwriter.generate_procedural_fallback(empire_art)
    assert "410" in fallback_en["script"] and "Empire State Building" in fallback_en["script"]
    # Verify Hinglish fallback directly without burning live API quota in unit tests
    orig_keys = scriptwriter.keys
    scriptwriter.keys = []
    try:
        fallback_hi = scriptwriter.generate_hindi_hinglish_script(fallback_en, empire_art, job_id=9991)
    finally:
        scriptwriter.keys = orig_keys
    assert "410" in fallback_hi["hinglish_subtitles"]
    print("[4] Documentary topic classification & English/Hinglish fallback verified")

    # 4. Dynamic storyboard + frame rendering across topics
    topics = [
        (
            "How the Empire State Building Went Up in 410 Days",
            fallback_en["script"],
            "architecture",
        ),
        (
            "DeepSeek-R1 Crushes Benchmarks at 5% Cost",
            "DeepSeek just dropped a 671B open-source reasoning model at 5 percent cost. Benchmarks hit 97 percent accuracy across math and code tasks.",
            "ai",
        ),
        (
            "Critical Zero-Day API Auth Bypass",
            "Hackers exploited a single missing header to bypass authentication across 50 million user accounts. Apply the emergency patch now.",
            "cyber",
        ),
        (
            "How Passkeys Defeat Phishing Attacks",
            "Passkeys maintain cryptographic domain binding over email links and explain why main password chains fail.",
            "cyber",
        ),
    ]
    for idx, (ttl, scr, expected_dom) in enumerate(topics, start=1):
        timeline, ctx = build_vox_storyboard(ttl, scr, duration=36.0, job_id=idx)
        assert ctx["domain"] == expected_dom, f"Expected domain {expected_dom}, got {ctx['domain']}"
        assert 7 <= len(timeline) <= 12, f"Expected 7-12 scenes, got {len(timeline)}"
        for b_i, beat in enumerate(timeline):
            assert 0 <= beat["accent_idx"] < len(beat["headline_words"])
            if b_i > 0:
                assert beat["scene"] != timeline[b_i - 1]["scene"], f"Repeated consecutive scene {beat['scene']} on job {idx}"
            mid_t = (beat["start"] + beat["end"]) * 0.5
            frame = render_vox_collage_frame(mid_t, 36.0, timeline, ctx)
            assert frame.size == (1080, 1920)
    print("[5] Dynamic storyboard & 1080x1920 frame rendering verified for Architecture, AI, and Cyber topics")
    # 4B. Explainer paper-board storyboard + continuous gliding camera frames + SFX
    ex_tl, ex_ctx = build_explainer_storyboard(
        "Critical Zero-Day API Auth Bypass",
        "Hackers exploited a single missing header to bypass authentication across 50 million user accounts. Apply the emergency patch now.",
        duration=36.0,
        job_id=2,
    )
    assert 7 <= len(ex_tl) <= 10, f"Expected 7-10 explainer cards, got {len(ex_tl)}"
    for b_i, beat in enumerate(ex_tl):
        if b_i > 0:
            assert beat["world_y"] > ex_tl[b_i - 1]["world_y"], "Explainer camera must glide monotonically down board"
            assert beat["scene"] != ex_tl[b_i - 1]["scene"], f"Repeated explainer scene {beat['scene']}"
        ex_frame = render_explainer_frame((beat["start"] + beat["end"]) * 0.5, 36.0, ex_tl, ex_ctx)
        assert ex_frame.size == (1080, 1920)
    ex_cues = vox_sfx_engine.plan_sfx_cues(ex_tl)
    assert len(ex_cues) >= len(ex_tl)
    print("[5B] Explainer paper-board storyboard, gliding 1080x1920 frames & SFX verified")

    # 4C. Zack D. 3D X-Ray & SaaS Launch storyboards + 1080x1920 frame rendering
    zk_tl, zk_ctx = build_zack_storyboard(
        "How Zero-Day Memory Overflows Crack Hardware",
        "Inside the microchip, attackers slip a payload through the cold buffer. Here is the secret: laser isolation seals the core.",
        duration=34.0,
        job_id=3,
    )
    assert 7 <= len(zk_tl) <= 11
    for beat in zk_tl:
        zf = render_zack_3d_frame((beat["start"] + beat["end"]) * 0.5, 34.0, zk_tl, zk_ctx)
        assert zf.size == (1080, 1920)

    ss_tl, ss_ctx = build_saas_storyboard(
        "DeepSeek-R1 Launches 5% Cost Reasoning Engine",
        "Ship frontier reasoning models 10 times faster. Watch latency collapse while benchmark accuracy hits 97 percent.",
        duration=34.0,
        job_id=4,
    )
    assert 7 <= len(ss_tl) <= 10
    for beat in ss_tl:
        sf = render_saas_launch_frame((beat["start"] + beat["end"]) * 0.5, 34.0, ss_tl, ss_ctx)
        assert sf.size == (1080, 1920)
    print("[5C] Zack 3D X-Ray cutaway & SaaS Launch Bento Keynote 1080x1920 frames verified")

    # 5. Foley, Sub-Bass Bed, Hard Silence Windows & Vocal Reaction SFX
    sfx_assets = vox_sfx_engine.ensure_sfx_assets()
    assert len(sfx_assets) == 9
    for name, fpath in sfx_assets.items():
        assert os.path.exists(fpath) and os.path.getsize(fpath) > 1000, f"Invalid SFX asset {name}"
    sub_bed = vox_sfx_engine.get_sub_bed_path()
    assert os.path.exists(sub_bed) and os.path.getsize(sub_bed) > 100_000
    tl, _ = build_vox_storyboard(topics[0][0], topics[0][1], duration=34.0, job_id=1)
    sample_vcues = [
        {"cue": "bass_impact", "time": 0.0},
        {"cue": "reaction_pop", "time": 4.2},
        {"cue": "hard_silence", "time": 9.48, "end": 9.78},
        {"cue": "bass_impact", "time": 9.8},
    ]
    sws = vox_sfx_engine.extract_silence_windows(sample_vcues)
    assert sws == [(9.48, 9.78)]
    cues = vox_sfx_engine.plan_sfx_cues(tl, voice_cues=sample_vcues)
    assert len(cues) >= len(tl)
    print(f"[6] Foley, Sub-Bed WAV, Hard Silence & Reaction SFX verified ({len(sfx_assets)} SFX + sub_bed, {len(cues)} cues)")

    # 5B. Strictly Male Voice Presets across ALL 5 pools
    female_voices = {"en-US-AriaNeural", "en-GB-SoniaNeural", "hi-IN-SwaraNeural"}
    for preset in VOX_COLLAGE_PRESETS + EXPLAINER_PRESETS + ZACK_3D_PRESETS + SAAS_LAUNCH_PRESETS + STYLE_PRESETS:
        assert preset["voice"] not in female_voices, f"Non-male voice in preset {preset['id']}: {preset['voice']}"
    en_style = style_rotator.get_style_for_job(1)
    assert en_style["voice"] not in female_voices and not en_style["voice"].startswith("hi-"), f"Expected male English voice, got {en_style['voice']}"

    beats = voice_engine._split_expressive_beats(
        "DeepSeek-R1 crushed benchmarks at 5% cost. Wait, how did 57,000 GPUs lose? Here is the secret: smart routing."
    )
    assert len(beats) >= 4, f"Expected >= 4 expressive beats, got {beats}"
    assert any("57,000" in b for b in beats), f"Broken number comma in beats: {beats}"
    assert voice_engine._detect_sentence_tone(beats[0], 0, len(beats)) == SENTENCE_TONES["hook"]
    assert voice_engine._detect_sentence_tone("Wait.", 1, len(beats)) == SENTENCE_TONES["reaction"]
    assert voice_engine._detect_sentence_tone("Here is the secret:", 2, len(beats)) == SENTENCE_TONES["reveal"]

    # 5C. English-only spoken numbers for Instagram & Facebook Hindi speech
    conv1 = convert_numbers_to_english_speech("1930 में 102 मंजिला इमारत सिर्फ 410 दिनों में 5% खर्च और 5 करोड़ में बनी।")
    assert "nineteen thirty" in conv1 and "one hundred two" in conv1 and "four hundred ten" in conv1
    assert "five percent" in conv1 and "fifty million" in conv1
    assert not any(ch.isdigit() for ch in conv1), f"Digits remained in: {conv1}"

    conv2 = convert_numbers_to_english_speech("DeepSeek-R1 ने 19 बिलियन स्विच और 2FA को दस गुना तेज कर दिया।")
    assert "nineteen billion" in conv2 and "two F A" in conv2 and "ten times" in conv2 and "DeepSeek R one" in conv2

    conv3 = convert_numbers_to_english_speech("जवाब दो और कर दो, यह एक अच्छा काम है।")
    assert "two" not in conv3 and "one" not in conv3, f"False positive Hindi verb/article replaced: {conv3}"

    # Verify pause-preserving Hinglish subtitle alignment across expanded English numbers
    mock_audio_timings = [
        {"word": "sirf", "start": 0.0, "end": 0.3},
        {"word": "four", "start": 0.3, "end": 0.5},
        {"word": "hundred", "start": 0.5, "end": 0.8},
        {"word": "ten", "start": 0.8, "end": 1.0},
        {"word": "dino", "start": 1.35, "end": 1.7},  # 0.35s dramatic pause
    ]
    aligned_hi = subtitle_engine.align_text_to_word_timings("sirf 410 dino", mock_audio_timings, 2.0)
    assert len(aligned_hi) == 3
    assert aligned_hi[2]["start"] >= 1.0, f"Alignment ignored dramatic pause: {aligned_hi}"
    print("[7] Male-only voice presets, reaction beat splitting, English number normalizer, and pause-synced alignment verified")

    # 6. Vox Collage ASS subtitles & torn-paper headline card
    timings = [
        {"word": "410", "start": 0.0, "end": 0.4},
        {"word": "days", "start": 0.4, "end": 0.8},
        {"word": "only", "start": 0.8, "end": 1.2},
    ]
    ass_path = subtitle_engine.generate_ass_subtitles(
        timings, job_id=9801, font_name="Gloock", font_size=74, highlight_color="&H00EB6325&", subtitle_style="vox_collage"
    )
    ass_text = Path(ass_path).read_text(encoding="utf-8")
    assert "Gloock" in ass_text and "BorderStyle" in ass_text and "&H00D65F1D&" in ass_text

    card_path = video_compositor.create_headline_card(
        "How the Empire State Building Went Up in 410 Days",
        "General Documentary",
        job_id=9801,
        visual_style="vox_collage",
    )
    assert os.path.exists(card_path) and os.path.getsize(card_path) > 5000

    ex_ass_path = subtitle_engine.generate_ass_subtitles(
        timings, job_id=9802, font_name="Gloock", font_size=76, highlight_color="&H004A5DE8&", subtitle_style="explainer"
    )
    ex_ass_text = Path(ex_ass_path).read_text(encoding="utf-8")
    assert "Explainer Paper Board Subtitles" in ex_ass_text and "&H004A5DE8&" in ex_ass_text

    ex_card_path = video_compositor.create_headline_card(
        "Why Passkeys Beat SMS 2FA Every Time",
        "Offensive Cybersecurity",
        job_id=9802,
        visual_style="explainer",
    )
    assert os.path.exists(ex_card_path) and os.path.getsize(ex_card_path) > 5000

    zk_ass = subtitle_engine.generate_ass_subtitles(
        timings, job_id=9803, font_name="Anton", font_size=84, highlight_color="&H00EED322&", subtitle_style="zack_3d"
    )
    assert "Zack 3D X-Ray Studio Subtitles" in Path(zk_ass).read_text(encoding="utf-8")
    zk_card = video_compositor.create_headline_card("Inside 3nm Silicon", "Hardware", job_id=9803, visual_style="zack_3d")
    assert os.path.exists(zk_card)

    ss_ass = subtitle_engine.generate_ass_subtitles(
        timings, job_id=9804, font_name="Archivo Black", font_size=78, highlight_color="&H0043EFB8&", subtitle_style="saas_launch"
    )
    assert "SaaS Launch Motion Subtitles" in Path(ss_ass).read_text(encoding="utf-8")
    ss_card = video_compositor.create_headline_card("DeepSeek 5% Cost", "Frontier AI", job_id=9804, visual_style="saas_launch")
    assert os.path.exists(ss_card)
    print("[8] Vox Collage, Explainer, Zack 3D & SaaS Launch ASS subtitles + cards verified")

    # 7. Style Bibles + Pre-Render Shot Plan + Reference Video Analyzer + Draft-1 QA Gate
    for sname in ("vox_collage", "explainer", "zack_3d", "saas_launch"):
        assert len(style_analyzer.get_style_bible(sname)) > 100, f"Missing STYLE_BIBLE for {sname}"

    shot_plan = style_analyzer.create_shot_plan(9805, "Test Shot Plan", "Hook beat here. Turns out there was a secret bypass. Stay patched.", "zack_3d", 32.0)
    assert shot_plan["shot_count"] == 3 and shot_plan["bible_loaded"]
    assert any(s["hard_silence_before"] for s in shot_plan["shots"])

    sample_mp4 = BASE_DIR / "storage" / "videos" / "short_6.mp4"
    if sample_mp4.exists():
        qa_rep = quality_inspector.inspect_and_fix_video(str(sample_mp4), job_id=9806, auto_fix_audio=False)
        assert qa_rep["width"] == 1080 and qa_rep["height"] == 1920 and qa_rep["qa_passed"]
        assert os.path.exists(qa_rep["qa_sheet"])

        orig_learned = LEARNED_STYLES_FILE.read_text(encoding="utf-8") if LEARNED_STYLES_FILE.exists() else None
        try:
            learned_prof = style_analyzer.analyze_reference_video(str(sample_mp4), style_slug="_unit_test_ref")
            assert learned_prof["base_style"] in ("vox_collage", "explainer", "zack_3d", "saas_launch")
            assert os.path.exists(learned_prof["bible_path"]) and os.path.exists(learned_prof["contact_sheet"])
            assert learned_prof.get("pacing_profile") in ("sns-short", "youtube-talk", "podcast-natural")
            assert "median_pause_ms" in learned_prof.get("audio_pacing", {})
            assert "Speech-Band Pauses (120-3800 Hz)" in Path(learned_prof["bible_path"]).read_text(encoding="utf-8")
        finally:
            if orig_learned is None:
                LEARNED_STYLES_FILE.unlink(missing_ok=True)
            else:
                LEARNED_STYLES_FILE.write_text(orig_learned, encoding="utf-8")
            (STYLES_DIR / "STYLE_BIBLE__unit_test_ref.md").unlink(missing_ok=True)
    print("[9] Style Bibles, /plan storyboard, Reference Analyzer (/learn) audio pacing, & Draft-1 QA Gate verified")

    # 8. Audio Pausing, Naturality, Two-Layer Phonetics, & Sidechain Ducking
    spoken_sample = apply_spoken_phonetics("Run /zack-3d on stayingahead.com with FFmpeg and JSON over CLI...")
    assert "slash zack 3d" in spoken_sample and "stayingahead dot com" in spoken_sample and "ff-mpeg" in spoken_sample
    assert "jay-sawn" in spoken_sample and "C L I" in spoken_sample
    assert "—" in spoken_sample and "..." not in spoken_sample

    prof_short = resolve_pacing_profile("sns-short")
    prof_talk = resolve_pacing_profile(visual_style="vox_collage")
    prof_pod = resolve_pacing_profile("podcast-natural")
    assert prof_short["name"] == "sns-short" and prof_talk["name"] == "youtube-talk" and prof_pod["name"] == "podcast-natural"
    for p in (prof_short, prof_talk, prof_pod):
        assert p["pad_after_speech_ms"] > p["pad_before_speech_ms"]
        assert 3 <= p["micro_fade_ms"] <= 5

    long_line = "Engineers raised structural steel beams across Manhattan, which let crews rivet two entire floors every single day without slowing traffic below."
    subdivided = voice_engine._split_expressive_beats(long_line, max_words_per_beat=14)
    assert len(subdivided) >= 2 and all(len(b.split()) <= 15 for b in subdivided), f"Bad breath split: {subdivided}"

    spoken_timings = [
        {"word": "Use", "start": 0.0, "end": 0.25},
        {"word": "ff-mpeg", "start": 0.25, "end": 0.65},
        {"word": "with", "start": 0.65, "end": 0.85},
        {"word": "jay-sawn", "start": 0.85, "end": 1.30},
        {"word": "over", "start": 1.30, "end": 1.55},
        {"word": "C", "start": 1.55, "end": 1.72},
        {"word": "L", "start": 1.72, "end": 1.88},
        {"word": "I", "start": 1.88, "end": 2.10},
    ]
    display_aligned = subtitle_engine.align_text_to_word_timings("Use FFmpeg with JSON over CLI", spoken_timings, 2.2)
    assert [w["word"] for w in display_aligned] == ["Use", "FFmpeg", "with", "JSON", "over", "CLI"]
    assert display_aligned[-1]["start"] >= 1.45, f"CLI display align drifted: {display_aligned[-1]}"

    assert "deesser=i=0.4" in MALE_VOCAL_MASTER_FILTER and "alimiter=limit=0.891251" in MALE_VOCAL_MASTER_FILTER
    duck_filters = video_compositor._build_ducked_audio_filters(
        has_bed=True,
        active_style="vox_collage",
        silence_windows=[(1.2, 1.5)],
        pacing_prof=prof_talk,
        bed_input_idx=3,
    )
    duck_joined = ";".join(duck_filters)
    assert "dcshift=shift=0.000001" in duck_joined
    assert "sidechaingate=threshold=" in duck_joined
    assert "between(t,1.200,1.500)" in duck_joined
    clean_filters = video_compositor._build_ducked_audio_filters(
        has_bed=False,
        active_style="saas_launch",
        silence_windows=[],
        pacing_prof=prof_short,
        bed_input_idx=3,
    )
    assert len(clean_filters) == 1 and "sidechaingate" not in clean_filters[0]
    assert os.path.getsize(vox_sfx_engine.get_sub_bed_path()) > 100000
    print("[10] Two-layer phonetics, pacing profiles, clean voice bus, display caption recovery, & sidechaingate ducking verified")

    # 9. Hindi & Hinglish Audio Pausing, Phonetics, Unicode Reaction Beats, & Orphan Dash Filtering
    hi_sp = apply_spoken_phonetics("हैकर्स ने AI और FFmpeg से जेएसओएन फाइल लीक कर दी — bhai yeh hai real risk...")
    assert "A I" in hi_sp and "ff-mpeg" in hi_sp and "jay-sawn" in hi_sp
    assert "bhai" in hi_sp and "hai" in hi_sp and "hA" not in hi_sp

    assert is_hinglish_text("Code mein ek galti hai lekin sirf 410 log jaante hain")
    assert not is_hinglish_text("Engineers built the 102-story tower in 410 days")

    assert voice_engine._detect_sentence_tone("सुनो जरा", 1, 5) is SENTENCE_TONES["reaction"]
    assert voice_engine._detect_sentence_tone(convert_numbers_to_english_speech("410 दिनों में काम पूरा हुआ"), 2, 5) is SENTENCE_TONES["stat"]

    long_hi = "हैकर्स ने AI और FFmpeg का इस्तेमाल करके four hundred ten सर्वर्स पर बड़ी तेजी से कब्जा कर लिया और सारा डेटा निकाल लिया।"
    hi_beats = voice_engine._split_expressive_beats(apply_spoken_phonetics(long_hi), max_words_per_beat=14)
    assert len(hi_beats) >= 2 and all(len(b.split()) <= 14 for b in hi_beats), f"Bad Hindi split: {hi_beats}"

    long_hg = "Code mein ek choti si galti ne fifty million accounts leak kar diye jiske baad hackers ne ten times speed se API aur CLI par attack kiya"
    hg_beats = voice_engine._split_expressive_beats(apply_spoken_phonetics(long_hg), max_words_per_beat=14)
    assert len(hg_beats) >= 2 and all(len(b.split()) <= 14 for b in hg_beats), f"Bad Hinglish split: {hg_beats}"

    hi_mock_timings = [
        {"word": "Suno", "start": 0.0, "end": 0.35},
        {"word": "four", "start": 0.60, "end": 0.80},
        {"word": "hundred", "start": 0.80, "end": 1.05},
        {"word": "ten", "start": 1.05, "end": 1.25},
        {"word": "files", "start": 1.25, "end": 1.55},
        {"word": "A", "start": 1.55, "end": 1.72},
        {"word": "I", "start": 1.72, "end": 1.90},
        {"word": "se", "start": 1.90, "end": 2.10},
        {"word": "leak", "start": 2.10, "end": 2.40},
    ]
    hg_aligned = subtitle_engine.align_text_to_word_timings("Suno — 410 files AI se leak", hi_mock_timings, 2.5)
    hg_words = [w["word"] for w in hg_aligned]
    assert hg_words == ["Suno", "410", "files", "AI", "se", "leak"], f"Bad Hinglish caption recovery: {hg_words}"
    print("[11] Hindi Devanagari & Romanized Hinglish phonetics, one-breath splitting, reaction matra boundaries, & dash-free caption alignment verified")

    # 10. VoiceStudio Client, Beat-by-Beat Synthesis Bridge, Strict Error & Dashboard Integration
    import json
    import math
    import struct
    import threading
    import wave
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from fastapi.testclient import TestClient
    from modules.dashboard import app as dashboard_app
    from modules.voicestudio_client import voicestudio_client, voicestudio_server, edge_rate_to_speed, tone_to_instructions

    assert edge_rate_to_speed("+14%") == 1.14 and edge_rate_to_speed("-10%") == 0.9
    assert "reveal" in tone_to_instructions(SENTENCE_TONES["reveal"]).lower()

    # Build valid 0.7s mono 16-bit WAV tone buffer for mock VoiceStudio /v1/audio/speech
    import io
    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        frames = bytearray()
        for idx_s in range(int(24000 * 0.7)):
            val = int(12000 * math.sin(2.0 * math.pi * 220.0 * idx_s / 24000.0))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    valid_wav_bytes = wav_buf.getvalue()
    captured_requests = []
    mock_state = {
        "installed": True,
        "accepted": True,
        "dep_accepted": True,
        "install_called": False,
        "accept_called": False,
        "accepted_repos": set(),
        "profile_locked": False,
        "generate_called": False,
        "lock_called": False,
    }

    class _MockVSHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/health":
                body = json.dumps({"status": "ok", "device": "vulkan", "engine": "omnivoice", "version": "0.6.1"}).encode()
            elif self.path == "/profiles":
                body = json.dumps([{
                    "id": "024abfa8",
                    "name": "Indian Male Narrator",
                    "kind": "design",
                    "language": "Hindi",
                    "seed": 42,
                    "is_locked": mock_state["profile_locked"],
                    "locked_audio_path": "024abfa8_locked.wav" if mock_state["profile_locked"] else None,
                }]).encode()
            elif self.path == "/engines/tts":
                body = json.dumps({"active": "omnivoice", "active_model": "omnivoice-base-Q4_K_M", "backends": [{"id": "omnivoice", "available": True}]}).encode()
            elif self.path == "/v1/audio/voices":
                body = json.dumps({"voices": [{"id": "default", "voice_id": "default", "name": "Default", "type": "profile"}], "engines": [{"id": "omnivoice", "available": True}]}).encode()
            elif self.path == "/models":
                body = json.dumps({
                    "target": "local",
                    "disk_free_gb": 20.0,
                    "models": [{
                        "repo_id": "KittenML/kitten-tts-mini-0.8",
                        "hf_repo": "KittenML/kitten-tts-mini-0.8",
                        "label": "KittenTTS",
                        "role": "TTS",
                        "engines": ["kittentts"],
                        "size_gb": 0.08,
                        "installed": mock_state["installed"],
                        "license_info": {"license": "Apache-2.0", "commercial_use": True},
                        "license_acceptance": {
                            "required": True,
                            "accepted": mock_state["accepted"],
                        },
                        "license_dependencies": [{
                            "repo_id": "eustlb/higgs-audio-v2-tokenizer",
                            "license": "Higgs Audio 2",
                            "required": True,
                            "accepted": mock_state["dep_accepted"],
                        }],
                    }],
                }).encode()
            elif self.path == "/models/install/status":
                body = json.dumps({"jobs": []}).encode()
            elif self.path == "/models/licenses/acceptance/KittenML/kitten-tts-mini-0.8":
                body = json.dumps({
                    "repo_id": "KittenML/kitten-tts-mini-0.8",
                    "required": True,
                    "accepted": mock_state["accepted"],
                    "license": "Apache-2.0",
                    "fingerprint": "v2:" + ("a" * 64),
                }).encode()
            elif self.path == "/models/licenses/acceptance/eustlb/higgs-audio-v2-tokenizer":
                body = json.dumps({
                    "repo_id": "eustlb/higgs-audio-v2-tokenizer",
                    "required": True,
                    "accepted": mock_state["dep_accepted"],
                    "license": "Higgs Audio 2",
                    "fingerprint": "v2:" + ("b" * 64),
                }).encode()
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(ln)
            if self.path == "/v1/audio/speech":
                captured_requests.append(json.loads(raw.decode("utf-8")))
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.end_headers()
                self.wfile.write(valid_wav_bytes)
            elif self.path == "/generate":
                mock_state["generate_called"] = True
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("X-Audio-Id", "take9812")
                self.end_headers()
                self.wfile.write(valid_wav_bytes)
            elif self.path == "/profiles/024abfa8/lock":
                mock_state["lock_called"] = True
                mock_state["profile_locked"] = True
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"locked": True, "profile_id": "024abfa8"}).encode())
            elif self.path == "/models/licenses/accept":
                payload = json.loads(raw.decode("utf-8") or "{}")
                acc_rid = payload.get("repo_id")
                mock_state["accept_called"] = True
                if acc_rid == "eustlb/higgs-audio-v2-tokenizer":
                    mock_state["dep_accepted"] = True
                else:
                    mock_state["accepted"] = True
                if acc_rid:
                    mock_state["accepted_repos"].add(acc_rid)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True, "accepted": True}).encode())
            elif self.path == "/models/install":
                mock_state["install_called"] = True
                mock_state["installed"] = True
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True, "started": True}).encode())
            elif self.path == "/engines/select":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True, "engine": "kittentts"}).encode())
            else:
                self.send_response(404)
                self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), _MockVSHandler)
    port = srv.server_port
    srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
    srv_thread.start()

    orig_vs_url = os.environ.get("VOICESTUDIO_URL")
    orig_vs_model = os.environ.get("VOICESTUDIO_MODEL")
    orig_vs_voice = os.environ.get("VOICESTUDIO_VOICE")
    orig_tone_mode = os.environ.get("VOICE_TONE_MODE")
    orig_sound_mode = os.environ.get("SOUND_EFFECTS_MODE")
    orig_omnivoice_cache = os.environ.get("OMNIVOICE_CACHE_DIR")
    orig_hf_cache = os.environ.get("HF_HUB_CACHE")
    orig_cfg_model = config.VOICESTUDIO_MODEL
    orig_cfg_voice = config.VOICESTUDIO_VOICE
    orig_cfg_tone = config.VOICE_TONE_MODE
    orig_cfg_sound = config.SOUND_EFFECTS_MODE
    env_file_path = BASE_DIR / ".env"
    orig_env_text = env_file_path.read_text(encoding="utf-8") if env_file_path.exists() else None
    try:
        os.environ.pop("OMNIVOICE_CACHE_DIR", None)
        os.environ.pop("HF_HUB_CACHE", None)
        os.environ["VOICESTUDIO_URL"] = f"http://127.0.0.1:{port}"
        os.environ["VOICESTUDIO_MODEL"] = "omnivoice"
        os.environ["VOICESTUDIO_VOICE"] = "Indian Male Narrator"
        os.environ["VOICE_TONE_MODE"] = "uniform"
        os.environ["SOUND_EFFECTS_MODE"] = "clean"
        voicestudio_client._profile_cache.clear()
        st = voicestudio_client.probe_status(timeout=1.5, force_refresh=True)
        assert st["reachable"] and st["healthy"] and st["ready_to_speak"] and st["device"] == "vulkan"

        vs_script = "Hold on. Wait, attackers bypassed FFmpeg and JSON checks! Here is how 410 nodes exposed everything. Update now."
        vs_audio, vs_words = voice_engine.generate_speech(
            vs_script,
            job_id=9812,
            voice="en-US-BrianMultilingualNeural",
            visual_style="vox_collage",
            provider="voicestudio",
        )
        assert os.path.exists(vs_audio) and os.path.getsize(vs_audio) > 4000
        assert mock_state["generate_called"] is True and mock_state["lock_called"] is True and mock_state["profile_locked"] is True
        assert len(captured_requests) >= 3, f"Expected beat-by-beat VoiceStudio requests, got {len(captured_requests)}"
        assert any("ff-mpeg" in r["input"] for r in captured_requests), "Spoken phonetics missing in VoiceStudio payload"
        assert {r.get("voice") for r in captured_requests} == {"024abfa8"}, (
            f"Expected all beats to use locked profile '024abfa8', got {[r.get('voice') for r in captured_requests]}"
        )
        assert len({r.get("speed") for r in captured_requests}) == 1, f"Uniform tone mode varied speed: {[r.get('speed') for r in captured_requests]}"
        assert len({r.get("instructions") for r in captured_requests}) == 1, f"Uniform mode varied instructions: {[r.get('instructions') for r in captured_requests]}"
        assert voice_engine.get_voice_cues(9812) == [], f"Clean sound mode emitted SFX cues: {voice_engine.get_voice_cues(9812)}"
        vs_display_words = [w["word"] for w in vs_words]
        assert "FFmpeg" in vs_display_words and "JSON" in vs_display_words

        # Also verify explicit opt-in expressive + cinematic mode emits beat tone shifts & hard_silence
        exp_before = len(captured_requests)
        voice_engine.generate_speech(
            vs_script,
            job_id=9814,
            voice="en-US-BrianMultilingualNeural",
            visual_style="vox_collage",
            provider="voicestudio",
            tone_mode="expressive",
            sound_mode="cinematic",
        )
        exp_reqs = captured_requests[exp_before:]
        assert len({r.get("speed") for r in exp_reqs}) >= 2, "Expressive opt-in mode should vary beat speeds"
        assert any(c.get("cue") == "hard_silence" for c in voice_engine.get_voice_cues(9814))

        client = TestClient(dashboard_app)
        home = client.get("/")
        assert home.status_code == 200
        assert "select-voice-provider" in home.text and "badge-voicestudio" in home.text
        assert "select-voice-tone-mode" in home.text and "select-sound-mode" in home.text
        assert "btn-voicestudio-power" in home.text and "link-voicestudio-ui" in home.text
        assert "btn-voicestudio-models" in home.text and "modal-voicestudio-models" in home.text
        assert home.headers.get("cache-control") == "no-store"
        cfg_ok = client.post("/api/voice-studio/config", json={"voice_tone_mode": "expressive", "sound_effects_mode": "bed_only"})
        assert cfg_ok.status_code == 200
        state_chk = client.get("/api/system-state")
        assert state_chk.status_code == 200 and state_chk.json()["voice_tone_mode"] == "expressive" and state_chk.json()["sound_effects_mode"] == "bed_only"
        cfg_bad = client.post("/api/voice-studio/config", json={"sound_effects_mode": "invalid_mode"})
        assert cfg_bad.status_code == 400
        client.post("/api/voice-studio/config", json={"voice_tone_mode": "uniform", "sound_effects_mode": "clean"})
        vs_api = client.get("/api/voice-studio/status")
        assert vs_api.status_code == 200 and vs_api.json()["ready_to_speak"] is True
        assert vs_api.json().get("profile_locked") is True
        assert vs_api.json().get("frontend_available") is True
        start_resp = client.post("/api/voice-studio/start")
        assert start_resp.status_code == 200 and start_resp.json().get("already_running") is True
        assert "python_exe" in voicestudio_server.get_status()
        assert "setup_state" in voicestudio_server.get_status()

        # Verify Linux/VPS cross-platform path resolution never leaks D:\VoiceStudio\... on POSIX deploys
        # and that /api/voice-studio/start triggers background setup instead of failing 400
        try:
            voicestudio_server._host_is_windows = lambda: False
            posix_paths = voicestudio_server._resolve_paths()
            assert "D:\\VoiceStudio" not in str(posix_paths["python"]), f"Windows path leaked into POSIX python path: {posix_paths}"
            assert str(posix_paths["python"]).replace("\\", "/").endswith("storage/voicestudio/venv/bin/python")
            assert "bash scripts/setup_voicestudio_linux.sh" in voicestudio_server.get_status().get("setup_command", "")
            os.environ["VOICESTUDIO_URL"] = "http://127.0.0.1:3999"
            setup_calls = []
            voicestudio_server.install_runtime = lambda wait=False: (setup_calls.append(wait) or {"started": True, "setup_state": "installing", "message": "mock install"})
            auto_start_resp = client.post("/api/voice-studio/start")
            assert auto_start_resp.status_code == 200 and auto_start_resp.json().get("installing") is True and len(setup_calls) == 1
        finally:
            voicestudio_server.__dict__.pop("_host_is_windows", None)
            voicestudio_server.__dict__.pop("install_runtime", None)

        # Verify un-installed / un-licensed VoiceStudio backend reports ready_to_speak=False
        # and Mission Control Model Manager enforces explicit license consent (403 -> 200)
        os.environ["VOICESTUDIO_URL"] = f"http://127.0.0.1:{port}"
        mock_state["installed"] = True
        mock_state["accepted"] = True
        mock_state["dep_accepted"] = False
        dep_unready_st = voicestudio_client.probe_status(timeout=1.5, force_refresh=True)
        assert dep_unready_st["healthy"] and dep_unready_st["ready_to_speak"] is False

        mock_state["installed"] = False
        mock_state["accepted"] = False
        mock_state["dep_accepted"] = False
        mock_state["install_called"] = False
        mock_state["accept_called"] = False
        mock_state["accepted_repos"].clear()
        unready_st = voicestudio_client.probe_status(timeout=1.5, force_refresh=True)
        assert unready_st["healthy"] and unready_st["ready_to_speak"] is False

        models_resp = client.get("/api/voice-studio/models")
        assert models_resp.status_code == 200
        models_payload = models_resp.json()
        kitten = next(m for m in models_payload["models"] if m["repo_id"] == "KittenML/kitten-tts-mini-0.8")
        assert kitten["size_gb"] == 0.08
        assert kitten["license_required"] is True and kitten["license_accepted"] is False
        assert "eustlb/higgs-audio-v2-tokenizer" in kitten["missing_licenses"]

        refuse_resp = client.post(
            "/api/voice-studio/models/install",
            json={"repo_id": "KittenML/kitten-tts-mini-0.8", "accept_license": False, "engine": "kittentts"},
        )
        assert refuse_resp.status_code == 403 and refuse_resp.json().get("license_required") is True
        assert mock_state["accept_called"] is False and mock_state["install_called"] is False

        ok_install = client.post(
            "/api/voice-studio/models/install",
            json={"repo_id": "KittenML/kitten-tts-mini-0.8", "accept_license": True, "engine": "kittentts"},
        )
        assert ok_install.status_code == 200
        assert mock_state["accept_called"] is True and mock_state["install_called"] is True
        assert {"KittenML/kitten-tts-mini-0.8", "eustlb/higgs-audio-v2-tokenizer"}.issubset(mock_state["accepted_repos"])
        assert ok_install.json()["voice_studio"]["ready_to_speak"] is True
        assert config.VOICESTUDIO_MODEL == "kittentts"

        # Verify strict mode fails fast when offline
        os.environ["VOICESTUDIO_URL"] = "http://127.0.0.1:1"
        strict_failed = False
        try:
            voice_engine.generate_speech("Quick check. Two beats here.", job_id=9813, provider="voicestudio")
        except RuntimeError:
            strict_failed = True
        assert strict_failed, "Strict provider='voicestudio' must raise RuntimeError when unreachable"
    finally:
        srv.shutdown()
        srv.server_close()
        if orig_vs_url is None:
            os.environ.pop("VOICESTUDIO_URL", None)
        else:
            os.environ["VOICESTUDIO_URL"] = orig_vs_url
        if orig_vs_model is None:
            os.environ.pop("VOICESTUDIO_MODEL", None)
        else:
            os.environ["VOICESTUDIO_MODEL"] = orig_vs_model
        if orig_vs_voice is None:
            os.environ.pop("VOICESTUDIO_VOICE", None)
        else:
            os.environ["VOICESTUDIO_VOICE"] = orig_vs_voice
        if orig_tone_mode is None:
            os.environ.pop("VOICE_TONE_MODE", None)
        else:
            os.environ["VOICE_TONE_MODE"] = orig_tone_mode
        if orig_sound_mode is None:
            os.environ.pop("SOUND_EFFECTS_MODE", None)
        else:
            os.environ["SOUND_EFFECTS_MODE"] = orig_sound_mode
        if orig_omnivoice_cache is None:
            os.environ.pop("OMNIVOICE_CACHE_DIR", None)
        else:
            os.environ["OMNIVOICE_CACHE_DIR"] = orig_omnivoice_cache
        if orig_hf_cache is None:
            os.environ.pop("HF_HUB_CACHE", None)
        else:
            os.environ["HF_HUB_CACHE"] = orig_hf_cache
        config.VOICESTUDIO_MODEL = orig_cfg_model
        config.VOICESTUDIO_VOICE = orig_cfg_voice
        config.VOICE_TONE_MODE = orig_cfg_tone
        config.SOUND_EFFECTS_MODE = orig_cfg_sound
        voicestudio_client._profile_cache.clear()
        if orig_env_text is not None:
            env_file_path.write_text(orig_env_text, encoding="utf-8")
    print("[12] VoiceStudio lock/seed consistency, uniform tone, clean sound, Model Manager, & Web UI verified")

    print("\n======================================================================")
    print("✅ ALL VOX COLLAGE TESTS PASSED SUCCESSFULLY!")
    print("======================================================================")


if __name__ == "__main__":
    run_tests()
