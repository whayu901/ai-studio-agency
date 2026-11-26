# Production modes

Two creation modes × four performance modes, all through the same pipeline and state machine.
**Silent Avatar + Voice-over is the default** for new campaigns, briefs and productions.

## Creation modes

**Original Creation** — campaign form → brief → concepts → script (custom or drafted) →
storyboard → provider prompts → manual render → QC → package.

**Reference Guided** — as above, plus first:
1. Upload a reference video you own or are authorized to use, and record the rights basis
   (`owned`, `licensed`, `written_permission`, `internal_test_only`) and a note. Nothing is downloaded
   from platforms.
2. Frames are extracted with FFmpeg (1/s, at most 60, spread over the video) into
   `outputs/<job>/reference/` with a timestamped `manifest.json`.
3. Analysis: in **manual** mode export `reference-analysis.md` and attach the listed frames in order
   in Claude; in **mock** mode only metadata is recorded and every visual aspect is "unknown".
   Audio, exact dialogue, off-frame action and motion between frames are always listed as unknown.
4. Concepts include "Adapted structure from the reference" (borrow pacing/format only;
   `must_not_copy` lists script, people, logos, music, distinctive scenes).

## Silent Avatar + Voice-over (default)

The avatar never speaks on camera and nothing is lip-synced. She communicates through expression,
eye movement, posture, gestures and how she handles the product; mouth relaxed and closed, natural
blinks, never a frozen face. Hook, introduction, selling points, demonstration and CTA are one
**separate narration track**, recorded by the user or made with an optional external TTS tool, and
mixed in editing. No paid TTS or video API is needed or called.

Contract (production schema **1.1**):

```json
{
  "performance_mode": "silent_avatar_voiceover",
  "audio_strategy": { "avatar_speaks": false, "lip_sync_required": false,
                      "voiceover_mode": "external_postproduction", "generation_audio": "none",
                      "narration_source": "undecided" },
  "clips": [{ "clip_id": "C01", "beat": "hook", "start_seconds": 0, "end_seconds": 8,
              "visual_prompt": "…", "avatar_expression": "…", "avatar_action": "…", "camera_direction": "…",
              "voiceover": { "text": "…", "start_seconds": 0.3, "end_seconds": 7.6, "delivery_style": "…" } }]
}
```

`clips[]` is the master timeline. `python3 tools/silent_avatar.py outputs/<job>/production.json`
compiles both Google Flow (`flow_prompts`) and Seedance (`seedance_prompts`) from the visual fields
only, sets `script` to the narration joined in order, validates, and writes separate exports in
`outputs/<job>/exports/`: `google-flow-prompts.md`, `seedance-prompts.md` (+
`seedance-first-frames.json`), `narration-script.md`, `narration.json`, `narration.srt`. When the
render-readiness checks pass the status becomes `READY_FOR_MANUAL_RENDER` with no manual step in
between; rendering, QC and approval stay with people. The dashboard runs the same compiler at the
Prompts stage (without touching status) and adds the narration files to the delivery package.

The validator (`tools/validate.py`, rules in `tools/narration.py`) rejects:

- audio strategy that lets the avatar speak, needs lip-sync, or isn't external post-production;
  `generation_audio: ambient` is allowed only as an explicit choice (warning);
- timeline gaps/overlaps, segments outside their clip or overlapping, narration that does not fit
  its window (≈ 2.0 words/s Indonesian, 2.3 English), provider prompts out of step with `clips[]`;
- a first sentence that does not land within 3 s, or a last segment without the brief's CTA (at
  `--check-ready`);
- `script` that differs from the joined segments; discounts, scarcity, testimonials, superlatives
  or durability claims that no verified claim backs;
- any dialogue field, quoted line, speaking / lip-sync / narration / music / subtitle request, or
  narration text in a visual prompt (negated phrases such as "she does not speak" are fine).

30–50 s ads are the target (warning outside it); 40 s = five 8 s clips on Flow or Seedance. The
worked example is `briefs/bostanten-wander-bag-silent-40/` (Female 02, BOSTANTEN handbag).
Planning prompt: `prompts/silent-avatar-voiceover.md`. QC: lip-sync is replaced by "mouth
relaxed, no speech-like movement" (dashboard QC15; CLI QC08 relabelled).

## Performance modes

| | Talking Influencer | Fashion / Product Showcase | Voice-over Showcase |
|---|---|---|---|
| Character speaks on camera | yes | no | no |
| Script | custom (exact or editable) or drafted from verified claims | none (custom text kept for captions only) | narration, recorded separately |
| Shot `dialogue` | spoken lines | always null | narration lines (timing only) |
| Render prompt `dialogue` | the line(s) | null + "does not speak" | null + "does not speak" |
| Motion | gestures on stressed words | pose-hold-turn, product from 2 angles | one action per narration line |
| Audio | on-camera dialogue; voice-over fallback if unverified | licensed music added in editing | own or licensed voice via `assemble.py --voiceover --voiceover-rights` |
| QC categories | all 14 | no audio/dialogue/lip-sync | no dialogue/lip-sync |

## Scripts

- **Exact-script mode** (default for custom scripts): the words are copied unchanged. The validator
  rejects any change; the Script tab is read-only. Turn it off in the campaign to allow trimming.
- **Speech duration** is estimated at 2.0 words/s (Indonesian) / 2.3 (English) with ~1 s of silence
  per clip; the campaign form and Script tab warn when a script is likely too long.
- Sentences are never split across clips.

## Multi-clip ads

Durations are split into equal clips no longer than the provider's `max_clip_seconds`
(Flow config 8 s: 8 → 1, 16 → 2, 24 → 3, 30 → 4×7.5; Seedance config 10 s: 30 → 3×10). A continuity
manifest lists, for each cut, the previous clip's end state and what must carry over (face, hair,
wardrobe, product side and strap, setting and light). Consistent faces, perfect lip-sync and
seamless transitions are goals to check in QC, never guarantees.
