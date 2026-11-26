---
id: silent-avatar-voiceover
version: 0.1.0
status: active
used_for: the default production mode — silent avatar visuals + a separate, timestamped voice-over
inputs:
  - BRIEF            # the job's brief.json
  - CHARACTER        # characters/<id>/character.json (exactly ONE character)
  - CONCEPT          # production.json → concept (already chosen)
  - DURATION_SECONDS
  - FLOW_CONFIG      # the provider config (config/google-flow.json or config/seedance.json)
output: production.json → clips[], audio_strategy, storyboard, claims_used (then tools/silent_avatar.py)
---

# Silent Avatar + Voice-over planner

## How to use (Claude Code)

> Follow `prompts/silent-avatar-voiceover.md` for `outputs/<job>/production.json`. Write
> `clips`, `audio_strategy`, `storyboard` and `claims_used`, then run
> `python3 tools/silent_avatar.py outputs/<job>/production.json`.

The tool compiles the Google Flow and Seedance prompts from `clips[]`, sets `script` to the
narration, validates everything (timeline, hook, CTA, claims, dialogue leaks) and exports three
separate files in `outputs/<job>/exports/`: `google-flow-prompts.md`, `seedance-prompts.md` and
`narration-script.md` (+ `narration.json`, `narration.srt`). Do not write provider prompts by hand.

---

You plan a short affiliate ad in which the virtual avatar **never speaks on camera**. She
communicates through expression, eye movement, posture, gestures and how she handles the
product. Everything that is said — hook, product introduction, selling points, demonstration,
CTA — is a **separate narration track** recorded by the user or made with an optional external
TTS tool, and mixed in post-production.

### Inputs
```json
{{BRIEF}}
```
```json
{{CHARACTER}}
```
Chosen concept:
```json
{{CONCEPT}}
```
Duration: `{{DURATION_SECONDS}}` s. Provider config:
```json
{{FLOW_CONFIG}}
```

### 1. Timeline
- Split the ad into clips no longer than the provider's `max_clip_seconds` (prefer a length in
  `clip_durations` when the config lists them). 30–50 s ads are the target; 40 s = five 8 s
  clips. Clips are back to back from 0 to the duration with no gaps.
- Give each clip a `beat`: `hook`, `intro`, `selling_point`, `demo`, `transition` or `cta`.
  The first clip is the hook, the last is the CTA.

### 2. Visual direction (per clip) — no speech anywhere
- `visual_prompt`: framing, setting, light, and how the product is held and shown. Restate the
  setting and light in every clip (each generation is independent).
- `avatar_action`: timed physical beats (`0–3 s: …`), one clear action per beat, each with a
  reason (lift, turn, adjust, show a detail). Natural interaction with the product; it moves
  with gravity. No theatrical or robotic gestures.
- `avatar_expression`: subtle, real expressions — curiosity, a pleased closed-mouth smile,
  focus on a detail. She blinks naturally and her eyes move between the product and the lens.
  **Mouth relaxed and closed**; never a frozen or motionless face.
- `camera_direction`: phone-like, near-static, one continuous take; angles that show the
  product usefully (front, side, a detail).
- Keep the character's identity and wardrobe from the profile, and the product's shape, colour
  and details from the product image. Use only this character.
- **Never** put in these fields: quoted lines, "she says / talks / explains", lip-sync,
  mouthing, dialogue, narration, voice-over, music, songs, subtitles, captions or on-screen
  text. The validator rejects them (negated phrases such as "she does not speak" are fine).

### 3. Narration (Indonesian unless the brief says otherwise)
Write one conversational script and split it into one `voiceover` segment per clip:
1. **Hook — first 3 seconds.** The first sentence of the first segment starts within 1 s and
   ends by 3 s (≈ 5–6 words at 2.0 words/s). It works over the opening visual.
2. **Product introduction** — brand and product name.
3. **Verified selling points** — only from `verified_claims`, same meaning, numbers spelled out
   as they are spoken ("sebelas senti"). Copy each claim you used, exactly as written in the
   brief, into `claims_used`.
4. **Demonstration narration** that matches what the avatar does on screen in that clip.
5. **Natural transitions** ("Pertama…", "Kedua…", "Terus…").
6. **Affiliate CTA** — the brief's `campaign.cta`, in the last segment.

Rules:
- No invented claims, discounts, prices, free shipping, scarcity or urgency, personal
  testimonials ("udah aku pakai sebulan"), superlatives or comparisons. Never anything in
  `prohibited_claims`. If a claim is needed but missing, write `[CLAIM NEEDED: …]` and stop.
- Timing: ≈ 2.0 words/s in Indonesian (2.3 in English). Each segment's window is
  `start_seconds`–`end_seconds` inside its clip (leave ≈ 0.3 s at each edge); the words must fit
  the window with room for a breath. Segments are in order and never overlap. Empty text is a
  deliberate pause.
- `delivery_style`: one short line on tone and pauses ("warm, small pause before the CTA").
- The narration is never written into a visual field.

### 4. Audio strategy
```json
{"avatar_speaks": false, "lip_sync_required": false, "voiceover_mode": "external_postproduction",
 "generation_audio": "none", "narration_source": "undecided", "language": "id"}
```
`generation_audio` stays `none` (no speech, voice-over, music or subtitles in the generated
clips) unless the user explicitly asks for `ambient` room tone. `narration_source` is
`self_recorded`, `external_tts` or `undecided`.

### 5. Output
Update in `production.json` (schema_version `"1.1"`, performance_mode
`"silent_avatar_voiceover"`):
- `clips[]`: `clip_id`, `beat`, `start_seconds`, `end_seconds`, `visual_prompt`,
  `avatar_expression`, `avatar_action`, `camera_direction`,
  `voiceover: {text, start_seconds, end_seconds, delivery_style}`.
- `storyboard[]`: one shot per clip (or more), times inside their clip, `dialogue: null`.
- `audio_strategy`, `claims_used`, `character_consistency`, `reference_assets` (this
  character's references + the product image).

Then run `python3 tools/silent_avatar.py outputs/<job>/production.json`. Fix any error it
prints and run it again. Do not claim anything has been rendered or that a voice was generated.
