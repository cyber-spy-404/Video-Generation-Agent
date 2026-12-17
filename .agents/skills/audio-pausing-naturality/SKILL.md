---
name: audio-pausing-naturality
description: Apply human-grade audio pausing, phonetic spoken-vs-display separation, asymmetric breath margins, sidechain auto-ducking, and broadcast loudness normalization learned from https://youtu.be/kgycqNmuw30 (HyperFrames + ffmpeg-skill pacing/audio workflows). Use whenever synthesizing narration, trimming silences, mixing sound beds, or aligning captions.
---

# Audio Pausing & Naturality Skill

Derived from the upstream skills demonstrated in **Google Antigravity Video Editing (`kgycqNmuw30`)**:
- `heygen-com/hyperframes` (`script-voice.md`, `lexicon.json`, `align-captions.mjs`)
- `kajisho5/ffmpeg-skill` (`audio.py`, `silence.py`, `_common/pacing.py`, `_common/pacing_edit.py`)

## 1. Two-Layer Script Contract (`display` vs `spoken`)
- Never corrupt onscreen captions with TTS pronunciation hacks, and never let TTS mangle tech tokens.
- Apply `references/phonetic-lexicon.json` on the **spoken** string only (across English, Devanagari Hindi, and Romanized Hinglish):
  - Replace unreliable TTS ellipses (`...`) with em-dash phrasing (`—`).
  - Expand initialisms (`AI` -> `A I` case-sensitively so Hinglish `hai`/`bhai` stay intact, `API` -> `A P I`, `CVE` -> `C V E`), Devanagari tech clusters (`जेएसओएन` -> `jay-sawn`, `एफएफएमपेग` -> `ff-mpeg`, `सीएलआई` -> `C L I`, `एसक्यूएल` -> `S Q L`), and pronounceable acronyms (`JSON` -> `jay-sawn`, `FFmpeg` -> `ff-mpeg`, `Linux` -> `linnucks`).
  - Convert slash commands (`/name` -> `slash name`) and numbers into spoken English words across Hindi & Hinglish audio before TTS synthesis, while aligning spoken word durations back onto intact `display` caption words (filtering orphan `—` punctuation tokens).

## 2. One-Breath Clause Cadence (`<= 12-14 words`) & Asymmetric Breath Margins
- Split long sentences (>14 words) at natural comma and English/Hindi/Hinglish conjunction boundaries (`which`, `while`, `because`, `without`, `jisne`, `jiske`, `kyunki`, `lekin`, `magar`, `जिसने`, `जिसके`, `क्योंकि`, `लेकिन`, `मगर`, `करके`) so narration breathes smoothly between clauses instead of rushing.
- Preserve **asymmetric breath headroom** on speech cuts/trims (`pad_before_speech_ms < pad_after_speech_ms`, e.g., `30ms` lead / `60ms` tail in `sns-short`; `55ms` lead / `115ms` tail in `youtube-talk`) so trailing breaths and resonant consonant endings never clip abruptly.
- Apply short `3-5ms` seam micro-fades (`afade`) at stitched beat boundaries to avoid digital click pops.

## 3. Pacing Profiles (`pacing-profile@1`)
- **`sns-short`** (`zack_3d`, `saas_launch`, `dark_cyber`): snappy short-form cadence (`target_keep_silence_ms: 90ms`, `max: 180ms`, `30ms` lead / `60ms` tail, `<=12 words/beat`).
- **`youtube-talk`** (`vox_collage`, `explainer`): documentary conversational cadence (`target: 220ms`, `max: 360ms`, `55ms` lead / `115ms` tail, `<=14 words/beat`).
- **`podcast-natural`**: relaxed long-form feel (`target: 420ms`, `max: 780ms`, `120ms` lead / `200ms` tail, `<=16 words/beat`).
- Keep deliberate pre-climax **Hard Silence (`290-340ms`)** protected right before a reveal impact.

## 4. Natural Voice Post Chain & Sidechain Auto-Ducking
- **Voice Chain**: `highpass=f=80`, `deesser=i=0.4` (tames TTS sibilance), warm chest EQ (`135Hz` +2.5dB), presence EQ (`3100Hz` +1.4dB), `acompressor`, soft `-1 dBFS` limiter (`alimiter=limit=0.891251`).
- **Auto-Ducked Ambient Bed (`sidechaingate`)**: Feed narration (with `dcshift=shift=0.000001` so zero samples do not latch the gate) into FFmpeg `sidechaingate` to duck ambient room/sub-bed `-12 dB` during speech (`attack=20ms`, `release=320-380ms`) and let room tone breathe up naturally during pauses — except muted `0.0` during protected pre-climax `hard_silence` windows.
- **Final Mix Verification**: Master to `-14.0 LUFS` (`TP=-1.5 dB`), resampled cleanly to `44100 Hz`.
