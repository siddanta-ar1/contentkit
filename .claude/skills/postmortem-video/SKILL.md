---
name: postmortem-video
description: Make a software-failure / cyber-breach postmortem video (YouTube Short or 8-12 min long-form) with the realism pipeline in content/postmortem-shorts. Use when the user wants a new postmortem episode, a Short or long-form cut of one, B-roll prompts, or to check/upload one.
---

# Postmortem video pipeline (realism edition)

Playbook (ideas, cadence, upload, metrics): `content/postmortem-shorts/PIPELINE.md`.
Builder: `content/postmortem-shorts/tools/build.py`. One `episode.yaml` drives both cuts.

```bash
PY=.venv/bin/python; B=content/postmortem-shorts/tools/build.py; EP=content/postmortem-shorts/episodes/NNN-slug
$PY $B $EP --format short --plan     # shot list, ASL check, B-roll prompts (fast, no render)
$PY $B $EP --format short            # 1080x1920 30fps, burned captions
$PY $B $EP --format long             # 1920x1080 24fps, SRT only
```
Then open `out/*-proof.jpg` and look at it, and read the analyze output. Never upload while
`facts_checked: false`.

## Stage rules (from the realistic-video skill set, adapted to a faceless channel)

**1. Cinematography literacy → shot design**
- Every B-roll shot gets: `shot` (wide | medium | close | insert), `light` (datacenter |
  office-night | window | trading-floor | overcast, or your own words with a Kelvin value),
  `move` (tripod | push | left | right | handheld). The builder maps size → lens/aperture
  (24mm f/8 wide … 100mm macro insert) and writes the prompt.
- Film grammar per chapter: establishing wide → medium → insert (hands, screen, cable,
  document) → back to data visual. Keep screen direction consistent across a sequence.
- One camera move per shot. Tripod when the subject moves; never move both.

**2. Generative systems → keyframe-first B-roll slots**
- B-roll is a `still` visual with a `file:`. Order of preference: real footage/photos you
  shot or that are CC0/PD/CC BY (record credit in `broll/CREDITS.md`) → AI keyframe made
  from `out/broll-prompts-*.md` on a GPU box (ComfyUI + Flux/Wan2.1) and saved at that path
  with `ai: true` (puts an on-screen AI ILLUSTRATION tag).
- Missing files render a B-ROLL NEEDED slate, so the cut always builds.
- I2V clips (`type: clip`, `file`, `start`): the builder uses only the first 85% (tails drift).

**3. Prompt engineering for physical realism**
- Appearance lives in the still prompt; physics lives in the motion prompt (`micro:`).
  One action per shot. Use micro-motion words: dust motes, LED flicker, cable sway, steam,
  paper settling. Negative prompt is added automatically (plastic, HDR, morphing, text, faces).
- Never generate recognizable faces, real people, real company logos, or "recreations" of
  the actual incident room. Illustrative environments only.

**4. Restoration / post** (CPU stages run in the builder; GPU stages are optional, off-box)
- Built in: one film LUT across the timeline, 35mm-style grain, halation pass, -14 LUFS master.
- Off-box only, for AI clips: CodeFormer (fidelity 0.7-0.8, only if a face slipped in: better to
  reject the shot), VEnhancer (noise aug 0.15-0.25), RIFE to 24 fps. Re-run the build after.

**5. Editing, colour, sound**
- ASL: Shorts 1.5-4 s, long-form 3.5-5.5 s. The builder flags shots over 5 s / 6.5 s: fix
  with a cutaway (`visuals:` list with `weight`).
- Sound: room tone under everything, quiet type-specific foley (click, tick, shutter), short
  small-room reverb on the voice. Own-voice takes in `takes/NN.wav` beat TTS for realism.

## Policy guardrails (from the market report)
- Every episode needs original analysis and the "what would have prevented it" beat.
- No AI persona giving finance/health/legal advice. Explain incidents, never advise.
- Sources from primary documents only (SEC, CISA, CSRB, court filings, vendor RCAs); list
  them in the description. Say "alleged" for unconvicted attackers.
