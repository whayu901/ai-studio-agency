#!/usr/bin/env python3
"""Silent avatar + separate voice-over: compile provider prompts and export the narration.

    python3 tools/silent_avatar.py outputs/<job>/production.json
    python3 tools/silent_avatar.py outputs/<job>/production.json --providers google_flow --out-dir outputs/<job>/exports

Reads the production's clips[] timeline (visual direction + one voice-over segment per clip) and:

1. compiles Google Flow prompts (flow_prompts) and Seedance / Dreamina prompts (seedance_prompts)
   from the visual fields only: the narration is never written into a video prompt and every
   prompt keeps dialogue = null;
2. sets script to the narration segments joined in order, fills each segment's
   estimated_seconds, and adds continuity links between clips;
3. validates the result (schema, timeline, hook, CTA, claims, dialogue leaks) and writes three
   separate exports: google-flow-prompts.md, seedance-prompts.md, narration-script.md, plus
   narration.json and narration.srt (timing cues for recording or an external TTS tool).

If the plan passes the render-readiness checks the status moves to READY_FOR_MANUAL_RENDER
(never further: rendering, review and approval stay with people). Nothing is rendered, nothing
calls a paid API, and no voice is generated.

Exit code 0 = compiled and valid (readiness blockers, if any, are printed), 1 = invalid, 2 = bad input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import narration as nar
import validate
from qc import MODE_LABELS

PROVIDERS = ("google_flow", "seedance")
COMPILER_VERSION = "0.1.0"

SILENT_AVOID = [
    "talking", "speaking", "lip-sync", "mouthing words", "open mouth as if speaking", "singing",
    "voice-over", "music", "subtitles", "captions", "on-screen text",
    "frozen or motionless face", "exaggerated, theatrical or robotic gestures",
    "different face", "extra fingers", "second product", "different product shape or colour",
    "logo changes", "camera cuts", "other brands",
]

SILENT_MOTION = [
    "She does not speak: lips stay relaxed and closed, or in a soft closed-mouth smile.",
    "Natural blinks and small, real facial expressions; the face is never frozen.",
    "Eyes move between the product and the lens; small head tilts are fine.",
    "Every movement has a reason (lift, turn, adjust); small balanced weight shifts, no choreography.",
    "Fingers wrap the handle or strap with real contact; the product swings a little and settles with gravity.",
    "Camera close to static, phone-like; one continuous take.",
]


class CompileError(Exception):
    pass


def _clean(text: str) -> str:
    """Drop parenthesised asides (e.g. '(assumed … confirm against the listing)') from brief lines."""
    return " ".join(re.sub(r"\s*\([^)]*\)", "", text).split())


def _sentence(text: str) -> str:
    t = text.strip()
    return t if not t or t[-1] in ".!?" else t + "."


def identity_line(character: dict) -> str:
    desc = character.get("physical_description")
    if desc:
        return f"The woman from the reference images. {desc}"
    return "The person in the attached reference images (keep her exact face, hair and body from those images)."


def _items(values: Sequence[str]) -> str:
    """'A, b, c' — list items read as one phrase (first letter of later items lowercased)."""
    out = [v.strip() for v in values if v.strip()]
    return ", ".join([out[0]] + [v[:1].lower() + v[1:] for v in out[1:]]) if out else ""


def wardrobe_line(character: dict) -> str:
    rules = character.get("styling_rules") or {}
    wardrobe = rules.get("default_wardrobe") or []
    acc = rules.get("accessories") or []
    out = f"Wardrobe: {_items(wardrobe)}." if wardrobe else "Wardrobe exactly as in the reference images."
    # A written physical description already names the accessories; repeating them only makes the prompt longer.
    if acc and not character.get("physical_description"):
        out += f" Accessories: {_items(acc)}."
    return out


def product_line(brief: dict) -> str:
    vis = [_clean(v) for v in brief["product"]["visual_identity"]][:3]
    return f"Keep the product's exact shape, colour and details from the product image: {'; '.join(v[:1].lower() + v[1:] for v in vis)}."


def _untimed(text: str) -> str:
    """'0–2 s: she lifts the bag' -> 'she lifts the bag' (for a still image)."""
    return re.sub(r"^\s*[\d.]+\s*[–-]\s*[\d.]+\s*s\s*:\s*", "", text)


LONG_PROMPT_WORDS = 220


def audio_line(strategy: dict) -> str:
    if strategy.get("generation_audio") == "ambient":
        return "Audio: quiet natural room tone only; no voice, no music."
    return "No voice, no music, no captions or on-screen text."


def character_refs(character: dict) -> Tuple[List[str], List[str]]:
    refs = character.get("references") or {}
    return list(refs.get("close_up") or []), list(refs.get("front") or [])


def _model(cfg: Optional[dict]) -> dict:
    if not cfg:
        raise CompileError("provider config is missing or invalid")
    return next((m for m in cfg["models"] if m["model_id"] == cfg["default_model_id"]), cfg["models"][0])


def _rights_for_character(character: dict) -> str:
    return "owned" if (character.get("commercial_use") or {}).get("authorized") else "unknown"


def _ensure_asset(assets: List[dict], path: str, kind: str, character_id: Optional[str], rights: str) -> None:
    if not any(a["path"] == path for a in assets):
        assets.append({"path": path, "kind": kind, "character_id": character_id, "rights_basis": rights})


# --------------------------------------------------------------------------- provider prompts


def flow_prompt(clip: dict, p: dict, brief: dict, character: dict, model: dict, strategy: dict, prev: Optional[str]) -> dict:
    close_up, front = character_refs(character)
    ingredients = (close_up[:1] + front[:1] + brief["product_images"][:1])
    if model.get("max_ingredients") is not None:
        ingredients = ingredients[: model["max_ingredients"]]
    modes = model["generation_modes"]
    mode = "ingredients_to_video" if "ingredients_to_video" in modes else modes[0]
    ar = p["aspect_ratio"]
    fmt = "Vertical 9:16" if ar == "9:16" else ar
    prompt = " ".join([
        f"{fmt} smartphone video, one continuous take, no cuts. Camera: {_sentence(clip['camera_direction'])}",
        identity_line(character),
        wardrobe_line(character),
        _sentence(clip["visual_prompt"]),
        f"Action: {_sentence(clip['avatar_action'])}",
        f"Expression: {_sentence(clip['avatar_expression'])}",
        "Natural blinks; her eyes move between the product and the lens; lips relaxed and closed, she does not speak.",
        product_line(brief),
        "Realistic hands and skin, true-to-life smartphone colour.",
        audio_line(strategy),
    ])
    notes = []
    if not model.get("verified"):
        notes.append("Model capabilities unverified — confirm mode and limits in Flow before generating.")
    if mode != "ingredients_to_video":
        notes.append(f"ingredients_to_video is not configured; using {mode}.")
    if nar.count_words(prompt) > LONG_PROMPT_WORDS:
        notes.append("Prompt is long because the profile's physical description is included; if Flow truncates it, drop that sentence and rely on the reference images.")
    notes.append("Silent avatar: no dialogue in Flow. The narration for this clip is in narration-script.md and is added in editing.")
    if model.get("generates_audio") is not False:
        notes.append("If Flow adds any speech or music, mute the clip audio in editing (assemble.py --clip-audio mute).")
    return {
        "clip_id": clip["clip_id"], "start_seconds": clip["start_seconds"], "end_seconds": clip["end_seconds"],
        "model_id": model["model_id"], "generation_mode": mode, "ingredients": ingredients,
        "start_frame": None, "end_frame": None, "prompt": prompt, "avoid": list(SILENT_AVOID),
        "dialogue": None, "continuity_from": prev, "notes": " ".join(notes),
    }


def seedance_prompt(clip: dict, p: dict, brief: dict, model: dict, strategy: dict, prev: Optional[str]) -> dict:
    modes = model["generation_modes"]
    mode = "image_to_video" if "image_to_video" in modes else modes[0]
    first = f"outputs/{p['job_id']}/frames/{clip['clip_id']}_first.png"
    prompt = " ".join([
        _sentence(clip["avatar_action"]),
        f"Expression: {_sentence(clip['avatar_expression'])}",
        "Natural blinks; eyes move between the product and the lens; lips relaxed and closed, she does not speak.",
        _sentence(clip["visual_prompt"]),
        "The first frame already shows her and the product: keep that face, hair, outfit and product unchanged.",
        product_line(brief),
        f"Camera: {_sentence(clip['camera_direction'])}",
        "Natural, unhurried movement; realistic hands.",
        audio_line(strategy),
    ])
    notes = []
    if not model.get("verified"):
        notes.append("Seedance capabilities unverified — confirm lengths and modes in Dreamina first.")
    notes.append(f"Make the first frame with the image prompt for {clip['clip_id']} (save it as {first}), then upload it in Dreamina.")
    notes.append("Silent avatar: no dialogue in Dreamina; narration is added in editing.")
    return {
        "clip_id": clip["clip_id"], "start_seconds": clip["start_seconds"], "end_seconds": clip["end_seconds"],
        "model_id": model["model_id"], "generation_mode": mode,
        "first_frame": first if mode == "image_to_video" else None, "reference_images": [],
        "prompt": prompt, "motion": list(SILENT_MOTION), "camera": clip["camera_direction"],
        "avoid": list(SILENT_AVOID), "dialogue": None, "continuity_from": prev, "notes": " ".join(notes),
    }


def first_frame_prompt(clip: dict, p: dict, brief: dict, character: dict) -> dict:
    close_up, front = character_refs(character)
    refs = ", ".join(close_up[:1] + front[:1]) or "the character's reference images"
    pose = _untimed(nar.sentences(clip["avatar_action"])[0]) if clip["avatar_action"].strip() else clip["avatar_action"]
    return {
        "clip_id": clip["clip_id"],
        "purpose": "first frame for Seedance image-to-video",
        "prompt": " ".join([
            f"Photorealistic {p['aspect_ratio']} smartphone photo, the first moment of clip {clip['clip_id']}.",
            identity_line(character), wardrobe_line(character),
            f"Pose: {_sentence(pose[:1].upper() + pose[1:])}", f"Expression: {_sentence(clip['avatar_expression'])} Lips closed.",
            _sentence(clip["visual_prompt"]), product_line(brief),
            f"Attach only {p['character_id']}'s reference images ({refs}) and the product photo.",
        ]),
        "save_as": f"outputs/{p['job_id']}/frames/{clip['clip_id']}_first.png",
    }


# --------------------------------------------------------------------------- compile


def compile_production(p: dict, brief: dict, character: dict, flow_cfg: Optional[dict], sd_cfg: Optional[dict],
                       providers: Sequence[str] = PROVIDERS) -> Tuple[dict, List[str], List[dict]]:
    """Return (new production, list of changes made, first-frame image prompts)."""
    if p.get("performance_mode") not in (None, nar.SILENT_MODE):
        raise CompileError(f"performance_mode is {p['performance_mode']!r}; this compiler is for {nar.SILENT_MODE}")
    if p["character_id"] != character["character_id"]:
        raise CompileError("character profile does not match the production's character_id (no substitutes)")
    timeline: List[dict] = p.get("clips") or []
    if not timeline:
        raise CompileError("clips[] is empty — write the timeline first (prompts/silent-avatar-voiceover.md)")
    q = json.loads(json.dumps(p))
    changes: List[str] = []
    q["schema_version"] = "1.1"
    q["performance_mode"] = nar.SILENT_MODE
    strategy = {**nar.DEFAULT_AUDIO_STRATEGY, **(q.get("audio_strategy") or {})}
    strategy.setdefault("language", brief["script"]["language"])
    q["audio_strategy"] = strategy
    language = brief["script"]["language"]

    for c in q["clips"]:
        c["voiceover"]["estimated_seconds"] = nar.estimate_seconds(c["voiceover"]["text"], language)
    script = " ".join(c["voiceover"]["text"].strip() for c in q["clips"] if c["voiceover"]["text"].strip())
    if validate.normalize_script(q["script"]) != validate.normalize_script(script):
        changes.append("script set to the voice-over segments joined in order")
    q["script"] = script

    for s in q["storyboard"]:
        if s.get("dialogue"):
            s["dialogue"] = None
            changes.append(f"shot {s['shot_id']}: dialogue cleared (narration lives in clips[].voiceover)")

    assets = q["reference_assets"]
    cid = character["character_id"]
    char_rights = _rights_for_character(character)
    product_rights = next((a["rights_basis"] for a in assets if a["kind"] == "product_image"), "unknown")
    for path in brief["product_images"][:1]:
        _ensure_asset(assets, path, "product_image", None, product_rights)

    images: List[dict] = []
    ids = [c["clip_id"] for c in q["clips"]]
    if "google_flow" in providers:
        model = _model(flow_cfg)
        q["flow_prompts"] = [flow_prompt(c, q, brief, character, model, strategy, ids[i - 1] if i else None) for i, c in enumerate(q["clips"])]
        for fp in q["flow_prompts"]:
            for path in fp["ingredients"]:
                if path.startswith("characters/"):
                    _ensure_asset(assets, path, "character_reference", cid, char_rights)
        changes.append(f"compiled {len(q['flow_prompts'])} Google Flow prompt(s)")
    if "seedance" in providers:
        model = _model(sd_cfg)
        q["seedance_prompts"] = [seedance_prompt(c, q, brief, model, strategy, ids[i - 1] if i else None) for i, c in enumerate(q["clips"])]
        images = [first_frame_prompt(c, q, brief, character) for c in q["clips"]]
        for sp in q["seedance_prompts"]:
            if sp["first_frame"]:
                _ensure_asset(assets, sp["first_frame"], "start_frame", None, product_rights if product_rights != "owned" else char_rights)
        close_up, front = character_refs(character)
        for path in close_up[:1] + front[:1]:
            _ensure_asset(assets, path, "character_reference", cid, char_rights)
        changes.append(f"compiled {len(q['seedance_prompts'])} Seedance prompt(s)")

    if not q.get("continuity"):
        wardrobe = (character.get("styling_rules") or {}).get("default_wardrobe") or []
        q["continuity"] = [
            {
                "from_clip": a["clip_id"], "to_clip": b["clip_id"],
                "end_state": _clean(a["avatar_action"])[:200],
                "carry_over": [
                    "Same face, hair and accessories",
                    ", ".join(wardrobe) if wardrobe else "Same wardrobe as the reference images",
                    "Same product, colour and strap set-up",
                    "Same setting and light direction",
                ],
            }
            for a, b in zip(q["clips"], q["clips"][1:])
        ]
        if q["continuity"]:
            changes.append(f"added {len(q['continuity'])} continuity link(s)")
    q["prompt_versions"].setdefault("silent-avatar-compiler", COMPILER_VERSION)
    return q, changes, images


# --------------------------------------------------------------------------- exports


def _fence(text: str) -> str:
    return f"```\n{text}\n```"


def narration_data(p: dict, brief: dict) -> dict:
    language = brief["script"]["language"]
    segments = []
    for c in p["clips"]:
        vo = c["voiceover"]
        segments.append({
            "clip_id": c["clip_id"], "beat": c.get("beat"),
            "start_seconds": vo["start_seconds"], "end_seconds": vo["end_seconds"],
            "start_timecode": nar.timecode(vo["start_seconds"]), "end_timecode": nar.timecode(vo["end_seconds"]),
            "text": vo["text"].strip(), "delivery_style": vo["delivery_style"], "words": nar.count_words(vo["text"]),
            "estimated_seconds": nar.estimate_seconds(vo["text"], language),
        })
    words = sum(s["words"] for s in segments)
    return {
        "job_id": p["job_id"], "performance_mode": p["performance_mode"], "language": language,
        "audio_strategy": p["audio_strategy"], "duration_seconds": p["duration_seconds"],
        "words": words, "estimated_speech_seconds": round(words / nar.rate_for(language), 2),
        "words_per_second": nar.rate_for(language), "script": p["script"], "claims_used": p.get("claims_used", []),
        "segments": segments,
    }


def narration_markdown(data: dict) -> str:
    job = data["job_id"]
    lines = [
        f"# Narration script: {job}",
        "",
        f"Voice-over for a {data['duration_seconds']:g} s silent-avatar ad · language `{data['language']}` · "
        f"{data['words']} words ≈ {data['estimated_speech_seconds']:g} s of speech at {data['words_per_second']:g} words/s.",
        "",
        "The avatar never speaks on camera. This narration is a **separate audio track**: it is not in any Google Flow or Seedance prompt.",
        "",
        "## Full script",
        "",
        _fence(data["script"]),
        "",
        "## Timed segments",
        "",
        "| Clip | In | Out | Narration | Delivery | Est. |",
        "|---|---|---|---|---|---|",
    ]
    for s in data["segments"]:
        text = s["text"].replace("|", "\\|") or "*(pause)*"
        lines.append(f"| {s['clip_id']} | {s['start_timecode']} | {s['end_timecode']} | {text} | {s['delivery_style']} | {s['estimated_seconds']:g} s |")
    lines += [
        "",
        "Leave the short gaps between segments as natural pauses.",
        "",
        "## Recording",
        "",
        "- **Your own voice:** record in a quiet room, phone close to your mouth, one take per segment or the whole script against the edit; save as `outputs/{job}/audio/narration.wav`.".format(job=job),
        "- **Optional external TTS:** paste one segment at a time and match the timings above. Use a stock or licensed voice only — never a clone of a real person — and keep the provider's licence. The studio does not call any TTS service.",
        "- `narration.srt` has the same timings, for lining up a recording or a TTS tool. Burn subtitles in only if you choose to in editing.",
        "",
        "Mix it in (clip audio muted, because the clips were planned silent):",
        "",
        _fence(f"python3 tools/assemble.py outputs/{job}/production.json --voiceover outputs/{job}/audio/narration.wav \\\n"
               "    --voiceover-rights own_recording --clip-audio mute"),
        "",
        "Use `--voiceover-rights licensed_tts` for a licensed TTS voice. A person reviews the edit before any delivery.",
        "",
    ]
    return "\n".join(lines)


def narration_srt(data: dict) -> str:
    out = []
    n = 0
    for s in data["segments"]:
        if not s["text"]:
            continue
        n += 1
        out += [str(n), f"{s['start_timecode'].replace('.', ',')} --> {s['end_timecode'].replace('.', ',')}", s["text"], ""]
    return "\n".join(out)


def flow_markdown(p: dict, models: Dict[str, dict]) -> str:
    lines = [
        f"# Google Flow prompts: {p['job_id']}",
        "",
        f"Silent avatar · {len(p['flow_prompts'])} clip(s) · {p['aspect_ratio']} · character `{p['character_id']}` only.",
        "No dialogue and no lip-sync: paste the prompts exactly. Narration is in `narration-script.md` and is added in editing.",
        "Nothing has been rendered; you render each clip by hand in Flow.",
        "",
    ]
    for c in p["flow_prompts"]:
        label = models.get(c["model_id"], {}).get("label", c["model_id"])
        lines += [f"## {c['clip_id']} · {c['start_seconds']:g}–{c['end_seconds']:g} s · {label} · {MODE_LABELS.get(c['generation_mode'], c['generation_mode'])}", ""]
        if c["ingredients"]:
            lines += ["**Upload, in this order:**", ""] + [f"{i}. `{x}`" for i, x in enumerate(c["ingredients"], 1)] + [""]
        lines += ["**Prompt:**", "", _fence(c["prompt"]), "", "**Avoid** (negative prompt, if Flow has the field):", "", _fence(", ".join(c["avoid"])), ""]
        if c.get("notes"):
            lines += [f"**Notes:** {c['notes']}", ""]
    return "\n".join(lines)


def seedance_markdown(p: dict, images: List[dict]) -> str:
    lines = [
        f"# Seedance / Dreamina prompts: {p['job_id']}",
        "",
        f"Silent avatar · {len(p['seedance_prompts'])} clip(s) · {p['aspect_ratio']} · character `{p['character_id']}` only.",
        "No dialogue and no lip-sync. Narration is in `narration-script.md` and is added in editing. Nothing has been rendered.",
        "",
    ]
    by_clip = {i["clip_id"]: i for i in images}
    for c in p["seedance_prompts"]:
        lines += [f"## {c['clip_id']} · {c['start_seconds']:g}–{c['end_seconds']:g} s · {c['model_id']} · {c['generation_mode']}", ""]
        img = by_clip.get(c["clip_id"])
        if img:
            lines += ["**1. First frame** (image prompt; attach only this character's references and the product photo):", "", _fence(img["prompt"]), ""]
        if c.get("first_frame"):
            lines += [f"**2. Upload in Dreamina:** `{c['first_frame']}`", ""]
        lines += ["**3. Motion prompt:**", "", _fence(c["prompt"]), "", "**Motion notes:**", ""] + [f"- {m}" for m in c["motion"]]
        lines += ["", f"**Camera:** {c['camera']}", "", f"**Avoid:** {', '.join(c['avoid'])}", ""]
        if c.get("notes"):
            lines += [f"**Notes:** {c['notes']}", ""]
    return "\n".join(lines)


def write_exports(p: dict, brief: dict, images: List[dict], flow_cfg: Optional[dict], out_dir: Path) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = narration_data(p, brief)
    files = {
        "narration-script.md": narration_markdown(data),
        "narration.json": json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        "narration.srt": narration_srt(data),
    }
    if p["flow_prompts"]:
        models = {m["model_id"]: m for m in (flow_cfg or {}).get("models", [])}
        files["google-flow-prompts.md"] = flow_markdown(p, models)
    if p.get("seedance_prompts"):
        files["seedance-prompts.md"] = seedance_markdown(p, images)
        files["seedance-first-frames.json"] = json.dumps({"job_id": p["job_id"], "prompts": images}, indent=2, ensure_ascii=False) + "\n"
    written = []
    for name, text in files.items():
        path = out_dir / name
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


# --------------------------------------------------------------------------- run


def run(production_path: Path, providers: Sequence[str] = PROVIDERS, out_dir: Optional[Path] = None,
        set_status: bool = True, root: Path = validate.REPO_ROOT) -> dict:
    """Compile, validate and export. Raises CompileError on bad input; returns a summary dict."""
    if not production_path.exists():
        raise CompileError(f"{production_path} not found")
    p = json.loads(production_path.read_text(encoding="utf-8"))
    brief_path = root / p["brief"]
    if not brief_path.exists():
        raise CompileError(f"brief {p['brief']} not found")
    brief, brep = validate.check_brief(brief_path, root)
    if brief is None or brep.errors:
        raise CompileError("brief is invalid: " + "; ".join(brep.errors))
    characters, crep = validate.load_characters(root)
    character = characters.get(p["character_id"])
    if character is None:
        raise CompileError(f"character {p['character_id']!r} is not usable ({'; '.join(crep.errors) or 'not in the registry'}); no substitute is used")
    flow_cfg, _ = validate.load_flow_config(root)
    sd_cfg, _ = validate.load_seedance_config(root)

    q, changes, images = compile_production(p, brief, character, flow_cfg, sd_cfg, providers)

    # Validate before replacing the file, so a bad timeline never overwrites a good plan.
    tmp = production_path.parent / f".{production_path.stem}.silent-compile.json"
    tmp.write_text(json.dumps(q, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        structural = validate.check_production(tmp, root=root)
        ready = validate.check_production(tmp, check_ready=True, root=root)
    finally:
        tmp.unlink(missing_ok=True)
    result = {"valid": structural.ok, "errors": structural.errors, "warnings": structural.warnings,
              "ready": ready.ok, "ready_errors": ready.errors, "changes": changes, "exports": [], "status": p["status"],
              "image_prompts": images}
    if not structural.ok:
        return result
    if set_status and ready.ok and q["status"] in ("DRAFT", "NEEDS_REVIEW"):
        q["status"] = "READY_FOR_MANUAL_RENDER"
        changes.append("status set to READY_FOR_MANUAL_RENDER (render readiness passed)")
    production_path.write_text(json.dumps(q, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    exports = write_exports(q, brief, images, flow_cfg, out_dir or production_path.parent / "exports")
    result["exports"] = [str(x) for x in exports]
    result["status"] = q["status"]
    return result


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("production", type=Path)
    ap.add_argument("--providers", default="google_flow,seedance", help="comma list: google_flow, seedance (default both)")
    ap.add_argument("--out-dir", type=Path, default=None, help="default: outputs/<job>/exports next to production.json")
    ap.add_argument("--no-status", action="store_true", help="never change the production status")
    args = ap.parse_args(argv)
    providers = [x.strip() for x in args.providers.split(",") if x.strip()]
    bad = [x for x in providers if x not in PROVIDERS]
    if bad or not providers:
        print(f"error: --providers must be a comma list of {', '.join(PROVIDERS)}", file=sys.stderr)
        return 2
    try:
        r = run(args.production, providers, args.out_dir, set_status=not args.no_status)
    except CompileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    rep = validate.Report()
    rep.errors, rep.warnings = r["errors"], r["warnings"]
    rep.print(f"{args.production} (silent avatar + voice-over)")
    for c in r["changes"]:
        print(f"   changed {c}")
    if not r["valid"]:
        print("error: the compiled plan is invalid; production.json was not changed", file=sys.stderr)
        return 1
    for e in r["ready_errors"]:
        print(f"   NOT READY {e}")
    for path in r["exports"]:
        print(f"Wrote {path}")
    print(f"Status: {r['status']} · {'ready for manual rendering' if r['ready'] else 'not ready to render yet (see above)'} · nothing has been rendered")
    return 0


if __name__ == "__main__":
    sys.exit(main())
