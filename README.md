# waitwhatphysics-engine

Deterministic vertical (`1080x1920`, `30 fps`) physics explainer renderer that turns declarative JSON episode specs into mastered H.264/AAC Shorts — complete with a 2.5D/3D perspective camera rig, procedural `48 kHz` stereo soundtrack synthesis, and automated HUD collision / safe-zone QA.

Powers the visual engine behind **Wait, What? Physics** (`@waitwhatphysics` on Instagram / `@waitwhatphysics8` on YouTube).

## Architecture

```
episode_spec.json
  ├── audio/generate_cosmic_score.py  ──► 48 kHz stereo WAV + beats_v2.json (loudness-targeted)
  └── template/render_episode.py      ──► Playwright Chromium captures 1080x1920 HTML5 Canvas frames
                                          ├── 0.25 s HUD overlap & safe-zone collision audit
                                          ├── Keyframes, contact sheet & safe-zone overlay PNGs
                                          └── FFmpeg H.264 High@4.1 (bt709, +faststart) + AAC 256k mux
```

## Key Features

- **7 parametric physics paradox engines** (`template/index.html` + `template/engines_extra.js`):
  1. `spring_paradox_3d` — Braess's Spring Paradox (*I cut one string and the weight went UP*)
  2. `brachistochrone_3d` — Straight Line Loses (cycloid vs. ramp)
  3. `falling_slinky_3d` — Levitating Bottom of a Falling Slinky
  4. `galilean_cannon_3d` — Super-Bounce Momentum Cannon
  5. `pendulum_resonance_3d` — Coupled Pendulum Energy Transfer
  6. `orbit_faster_3d` — Orbital Braking Makes You Speed Up
  7. `taut_rope_3d` — Why a Rope Can Never Be Pulled Perfectly Flat
- **Borderless floating editorial HUD** (`style_spec_v2_1.json`): glowing anchor dots, leader hairlines, mixed-case `Bahnschrift SemiCondensed` typography, and beat-synced word highlights with zero pill/card boxes.
- **Automated quality gates**: audits every `0.25 s` sample for HUD overlaps (`0`) and mobile UI safe-zone violations (`x: 68..918`, `y: 165..1540`), checks `ffprobe` codec/profile/color tags, and verifies loudness, true peak, and stereo correlation.
- **Procedural, copyright-safe audio** (`audio/generate_cosmic_score.py`): synthesizes an original `76–86 BPM` stereo score with a `0.12 s` pre-reveal vacuum drop directly from episode beat markers.
- **Validated episode queue & title guard** (`topic_queue.py`): strict JSON schema, human conversational title-style enforcement (`validate_title_style()`), non-repeating episode tracking, and optional LLM spec generation (reads `GROQ_API_KEY` or `GEMINI_API_KEY` from environment or local `.env` — never hardcoded). Includes **1 generic sample demo** (`episodes/ep01_cut_the_string/`).

## Quickstart

```bash
python -m pip install -r requirements.txt
playwright install chromium
# Requires ffmpeg and ffprobe on PATH (or WinGet Gyan.FFmpeg on Windows)

# 1. Synthesize score + beat map
python audio/generate_cosmic_score.py --spec episodes/ep01_cut_the_string/episode_spec.json

# 2. Fast 0.25 s HUD collision & safe-zone audit (no video render)
python template/render_episode.py --spec episodes/ep01_cut_the_string/episode_spec.json --audit-only

# 3. Full 1080x1920 30 fps render + mux + QA metrics
python template/render_episode.py --spec episodes/ep01_cut_the_string/episode_spec.json --final-name ep01_out.mp4
```

## Notes

- Zero cookies, API keys, credentials, or publishing automation are included in this repository.
- Licensed under the [MIT License](LICENSE).
