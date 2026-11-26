# AI Affiliate Studio (V7)

The primary screen (`/studio/affiliate`, also `/`) turns one **authorized reference video**, one
**affiliate product** and one **avatar** into a 30–50 s TikTok Shop / Shopee ad plan:

**Upload reference → Select product → Select avatar → Generate → Copy prompts.**

The avatar is **silent in every clip** (no dialogue, no lip-sync, mouth relaxed and closed). All
words are a separate Indonesian voice-over for post-production. Nothing is rendered and no paid
video API is called; Seedance / Dreamina and Google Flow are still used by hand.

Legacy campaign management, production jobs, manual QC, approvals and editors are unchanged and
live under **Advanced** in the sidebar (`/advanced`, `/campaigns`, `/jobs`, `/characters`,
`/settings`).

## What you get

| Section | Content |
|---|---|
| Viral hook analysis | Hook mechanisms, scene structure, camera angle, framing, background, lighting, motion, product interaction, pacing and CTA pattern — each marked observed / inferred / unknown from the frames. No views, engagement or conversion numbers are ever produced. |
| Three hooks + selection | Original hooks (≤ 5 words, so the hook lands in 3 s) from your Hook Library or built-in patterns, with a transparent fit checklist (not a performance prediction). |
| Voice-over | One Indonesian script and one timed segment per clip: hook, introduction, verified selling points, transitions, CTA. |
| Storyboard | Per clip: purpose, camera angle, framing, background, lighting, expression, gestures, product interaction, first-frame requirements, natural-motion notes, continuity. |
| Seedance package | First-frame image prompt + motion prompt per clip (`exports/seedance-package.json`). |
| Google Flow package | Upload order + prompt + avoid list per clip (`exports/google-flow-package.json`). |
| Voice-over package | Script and segments with timecodes (`exports/voiceover-package.json`, plus `narration-script.md` / `.srt`). |
| Checks | V01–V09, run automatically before export (below). |

The full plan is `outputs/<plan>/affiliate-plan.json` (schema `schemas/affiliate-plan.schema.json`).
It is **this studio's export format**, not an upload format for either provider.

## Pipeline

`tools/affiliate_plan.py` (rules) — each stage is idempotent and writes one file in `outputs/<plan>/`:

1. **preprocess** — FFmpeg frames + manifest (`tools/extract_frames.py`), rights basis recorded.
2. **vision** — Claude vision on up to 20 frames when `ANTHROPIC_API_KEY` and `ACS_AI_BUDGET_USD`
   are set (budget-capped, images counted in the estimate); otherwise a **labelled metadata-only**
   analysis, or a manual Claude analysis you import on the Reference tab.
3. **hooks** — reference hook analysis + 3 candidates + automatic selection.
4. **adaptation** — reusable patterns → original concept; nothing visual is borrowed when the
   evidence is metadata-only.
5. **voiceover** — clip plan + narration fitted to each clip (never split, never overfilled).
6. **storyboard** — `clips[]` (schema 1.1, extra fields: camera_angle, framing, background,
   lighting, gestures, product_interaction, first_frame, motion_notes, continuity).
7. **compile** — `production.json` + both providers' prompts via `tools/silent_avatar.py`.
8. **validate** — checks and credit plan.
9. **results** — `affiliate-plan.json` + the three packages.

The dashboard runs them in-process ("direct") or through **n8n workflow F**
(`acs-affiliate-studio`, contract `acs.affiliate.v1`). State is kept in the app's SQLite
(`affiliate_plans` table, additive migration). CLI:

```bash
python3 tools/affiliate_plan.py new --plan aff-bag-01 --character female_02 --brief briefs/bostanten-wander-bag/brief.json --duration 40
```

```bash
python3 tools/affiliate_plan.py run outputs/aff-bag-01
```

## Clip plans (credits)

Clips are as long as the shortest provider maximum allows (8 s with the current configs); a short
remainder is shared with the previous clip. 30 s → 8/8/8/6 (Seedance renders the 6 s clip as 8 s
and you trim it — flagged), 40 s → 5 × 8, 50 s → 5 × 8 + 5 + 5. One generation per clip and
provider; no money cost is estimated because per-generation prices are not configured.

## Automatic checks

| Id | Check | Fails when |
|---|---|---|
| V01 | JSON valid | schema errors |
| V02 | Exact duration and coverage | gaps, overlaps, wrong end |
| V03 | Consistent avatar and product ids | another character's image, missing product image, mixed models |
| V04 | Provider capabilities | clip too long, mode/aspect not configured (warning: render-and-trim, unverified config) |
| V05 | Unnecessary camera actions | warning on zoom, pan, orbit, dolly, tracking… |
| V06 | Clip complexity | warning on > 3 timed actions or > 70 words of action |
| V07 | Narration timing | segment does not fit, hook after 3 s, CTA missing |
| V08 | Verified claims only | unverified claim, discounts, scarcity, testimonials, superlatives |
| V09 | Silent avatar | any speech / lip-sync / narration / music / subtitle request or narration text in a visual prompt |

No approval screen sits between the stages. Approval for delivery is unchanged: a person reviews
renders and approves in the Advanced area.

## Hook Library (optional)

Put your own hook patterns in `config/hook-library.json` (schema
`schemas/hook-library.schema.json`); `{product}` and `{claim}` are filled in. Check it with
`python3 tools/validate.py hook-library`. Without the file, built-in patterns are used and labelled.

```json
{"schema_version": "1.0", "hooks": [
  {"hook_id": "pov-find", "language": "id", "mechanism": "curiosity", "template": "POV: nemu {product}", "source": "my notes"}
]}
```
