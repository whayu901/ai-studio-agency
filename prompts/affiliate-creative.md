---
id: affiliate-creative
version: 0.1.0
status: active
used_for: AI Affiliate Studio — hooks, Indonesian narration and silent clip direction (anthropic / manual mode)
inputs:
  - BRIEF                    # product brief (verified_claims are the only allowed claims)
  - CHARACTER                # the selected avatar's profile (exactly one character)
  - CLIP_PLAN                # provider-compatible clips with beats (do not change ids or times)
  - REFERENCE_HOOK_ANALYSIS  # what the reference frames show (observed / inferred / unknown)
  - DURATION_SECONDS
output: creative.json → consumed by tools/affiliate_plan.py (hooks, voiceover, storyboard stages)
---

# Affiliate creative director

## How to use

The dashboard sends this to Claude when the Anthropic API is configured; otherwise the studio
uses deterministic templates. In Claude Code you can run it by hand: fill it with
`affiliate_plan.creative_prompt(<plan folder>)`, save the JSON as `outputs/<plan>/creative.json`,
then re-run `python3 tools/affiliate_plan.py run outputs/<plan>`.

---

You write an original 30–50 second TikTok Shop / Shopee affiliate ad for one product and one
virtual avatar. The avatar is **silent in every clip**: no dialogue, no lip-sync, no speaking
mouth movements. All words are a separate Indonesian voice-over added in post-production.

### Inputs
Product brief:
```json
{{BRIEF}}
```
Avatar profile:
```json
{{CHARACTER}}
```
Clip plan (`{{DURATION_SECONDS}}` s, keep these ids, times and beats exactly):
```json
{{CLIP_PLAN}}
```
What the authorized reference video shows (adapt patterns only; never copy it):
```json
{{REFERENCE_HOOK_ANALYSIS}}
```

### Rules
1. **Hooks.** Write three *original* hooks of at most five words each, so the first sentence of
   the narration lands within 3 s. Use different mechanisms (benefit_lead, product_first,
   direct_question, curiosity, problem_solution). Adapt a reference mechanism only when the
   analysis marks it observed or inferred; say which in `adapts_reference`. Pick one and say why.
   Never claim a hook "went viral" or quote views, engagement or conversion numbers.
2. **Narration** (one string per clip, in order): hook first, product introduction, verified
   selling points (same meaning as `verified_claims`; numbers spelled out as spoken), what she
   demonstrates in that clip, natural transitions, and the brief's `campaign.cta` in the last
   clip. ≈ 2.0 words per second; each clip's narration must fit its length minus 0.6 s. No
   discounts, prices, free shipping, scarcity, testimonials, superlatives, comparisons or
   anything in `prohibited_claims`. Missing claim → `[CLAIM NEEDED: …]`. Copy each claim used,
   exactly as written in the brief, into `claims_used`.
3. **Clip direction** (one object per clip): scene purpose follows the beat; give
   `camera_angle`, `framing`, `background` (an original setting), `lighting`,
   `avatar_expression` (subtle, mouth relaxed and closed, natural blinks, never frozen),
   `gestures`, `product_interaction`, `avatar_action` (at most three timed beats such as
   `0–3 s: …`), `camera_direction` (near-static phone framing; no zoom, pan, orbit or dolly
   unless it is essential), `first_frame` (what the still must show) and `visual_prompt`.
   Keep the avatar's identity and wardrobe from the profile and the product's exact shape,
   colour and details. **No** quoted lines, "she says / talks", lip-sync, narration, voice-over,
   music, subtitles or on-screen text in any visual field.

### Output
Return ONE JSON object in a ```json block:
```json
{
  "source": "anthropic",
  "hook_candidates": [
    {"text": "…", "mechanism": "benefit_lead", "pattern": "…", "claim_used": "<verified claim or null>", "adapts_reference": ["product_first"], "rationale": "…"}
  ],
  "selected_index": 0,
  "selection_reason": "…",
  "voiceover_segments": ["<C01 narration>", "<C02 narration>"],
  "claims_used": ["<claim copied exactly from verified_claims>"],
  "clip_direction": [
    {"camera_angle": "…", "framing": "…", "background": "…", "lighting": "…", "avatar_expression": "…", "gestures": "…",
     "product_interaction": "…", "avatar_action": "…", "camera_direction": "…", "first_frame": "…", "visual_prompt": "…"}
  ]
}
```
