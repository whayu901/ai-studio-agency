#!/usr/bin/env python3
"""AI Affiliate Creative Studio: one authorized reference video + one product + one avatar ->
a 30–50 s silent-avatar affiliate ad plan (hooks, Indonesian voice-over, storyboard, and
separate Seedance / Google Flow / narration packages).

    python3 tools/affiliate_plan.py new --plan aff-bag-01 --character female_02 \\
        --brief briefs/bostanten-wander-bag/brief.json --duration 40 \\
        [--reference assets/reference-videos/ref.mp4 --rights owned]
    python3 tools/affiliate_plan.py run outputs/aff-bag-01            # every stage, in order
    python3 tools/affiliate_plan.py stage hooks outputs/aff-bag-01    # one stage (n8n calls these)

Stages (each reads the previous stage's file and writes its own; all are idempotent):

    preprocess  extract timestamped frames from the reference video (FFmpeg)
    vision      keep an imported / AI vision analysis, or write a metadata-only one (labelled)
    hooks       reference hook analysis, three original hook candidates, automatic selection
    adaptation  reusable creative patterns -> an original concept for this product and avatar
    voiceover   Indonesian narration, one timed segment per clip (hook first, CTA last)
    storyboard  clips[]: purpose, camera, framing, background, light, expression, gestures,
                product interaction, first frame, natural motion, continuity
    compile     production.json (schema 1.1) + Google Flow and Seedance prompts (silent_avatar.py)
    validate    JSON, timeline, IDs, provider limits, camera/complexity, narration, claims, silence
    results     affiliate-plan.json + separate seedance / google-flow / voiceover packages

Rules kept: the avatar never speaks (no dialogue, no lip-sync); narration never enters a visual
prompt; only verified claims; reference videos are analysed only when the user uploaded them
with a rights basis, and only their structure is adapted; no engagement or conversion numbers
are ever produced; nothing is rendered and no paid video API is called. The JSON packages are
this studio's export format, not an upload format of Seedance or Google Flow.

Creative text comes from deterministic templates (labelled "template") unless the dashboard
wrote creative.json from a configured Claude call (labelled "anthropic").
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import io
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import narration as nar
import silent_avatar
import validate
from qc import default_quality_checks

PLANNER_VERSION = "0.1.0"
STAGES = ("preprocess", "vision", "hooks", "adaptation", "voiceover", "storyboard", "compile", "validate", "results")
PROVIDERS = ("seedance", "google_flow")
MIN_SECONDS, MAX_SECONDS = 30.0, 50.0
VO_EDGE = 0.3
HOOK_MAX_WORDS = 5  # ≈ 2.5 s at 2.0 words/s, so the hook lands inside the first 3 s
PERFORMANCE_NOTE = ("Not available: the studio does not measure, estimate or invent views, engagement, "
                    "retention or conversion figures for the reference or the plan.")
CAMERA_ACTIONS = re.compile(r"\b(zoom\w*|pan(s|ning)?|orbit\w*|dolly|tracking|whip|crane|push[\s-]?in|pull[\s-]?out|rotat\w+|360|spin\w*|tilt(s|ing)? (up|down))\b", re.I)


class PlanError(Exception):
    pass


# --------------------------------------------------------------------------- files


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


class Plan:
    """The files of one plan folder (outputs/<plan_id>/)."""

    def __init__(self, folder: Path, root: Path):
        self.dir, self.root = folder, root
        self.request_path = folder / "request.json"
        if not self.request_path.exists():
            raise PlanError(f"{self.request_path} not found — create the plan with `affiliate_plan.py new`")
        self.request = _read(self.request_path)
        self.id = self.request["plan_id"]

    def path(self, name: str) -> Path:
        return self.dir / name

    def rel(self, name: str) -> str:
        return _rel(self.dir / name, self.root)

    def load(self, name: str) -> dict:
        p = self.path(name)
        if not p.exists():
            raise PlanError(f"{name} is missing — run the earlier stages first")
        return _read(p)

    def brief(self) -> dict:
        return _read(self.root / self.request["brief"])

    def character(self) -> dict:
        chars, rep = validate.load_characters(self.root)
        c = chars.get(self.request["character_id"])
        if c is None:
            raise PlanError(f"avatar {self.request['character_id']!r} is not usable ({'; '.join(rep.errors) or 'not in the registry'}); no substitute is used")
        return c


# --------------------------------------------------------------------------- new plan


def new_plan(plan_id: str, character_id: str, brief: str, duration: float, root: Path = validate.REPO_ROOT,
             reference: Optional[str] = None, rights: Optional[str] = None, rights_note: str = "",
             providers: Sequence[str] = PROVIDERS, product_image_rights: str = "owned", ai_mode: str = "mock") -> Path:
    if not re.match(r"^[a-z0-9][a-z0-9-]{1,63}$", plan_id):
        raise PlanError("plan id must be lowercase letters, digits and dashes")
    if not MIN_SECONDS <= duration <= MAX_SECONDS:
        raise PlanError(f"duration must be {MIN_SECONDS:g}–{MAX_SECONDS:g} seconds")
    if not providers or any(p not in PROVIDERS for p in providers):
        raise PlanError(f"providers must be from {', '.join(PROVIDERS)}")
    bpath = root / brief
    if not bpath.exists():
        raise PlanError(f"product brief {brief} not found")
    b, brep = validate.check_brief(bpath, root)
    if b is None or brep.errors:
        raise PlanError("product brief is invalid: " + "; ".join(brep.errors))
    ref = None
    if reference:
        if not reference.startswith("assets/reference-videos/"):
            raise PlanError("reference videos must be files you put in assets/reference-videos/ (nothing is downloaded)")
        if rights not in ("owned", "licensed", "written_permission", "internal_test_only"):
            raise PlanError("a reference video needs a rights basis: owned, licensed, written_permission or internal_test_only")
        if not (root / reference).exists():
            raise PlanError(f"reference video {reference} not found")
        ref = {"video": reference, "rights_basis": rights, "rights_note": rights_note}
    folder = root / "outputs" / plan_id
    if (folder / "request.json").exists():
        raise PlanError(f"outputs/{plan_id} already exists — pick another plan id")
    _write(folder / "request.json", {
        "schema_version": "1.0", "plan_id": plan_id, "character_id": character_id, "brief": brief,
        "duration_seconds": duration, "aspect_ratio": "9:16", "language": b["script"]["language"],
        "providers": list(providers), "product_image_rights": product_image_rights, "reference": ref,
        "ai_mode": ai_mode, "performance_mode": nar.SILENT_MODE, "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
    })
    return folder


# --------------------------------------------------------------------------- clip plan


def provider_models(root: Path, providers: Sequence[str]) -> Dict[str, dict]:
    out = {}
    if "google_flow" in providers:
        cfg, _ = validate.load_flow_config(root)
        out["google_flow"] = silent_avatar._model(cfg)
    if "seedance" in providers:
        cfg, _ = validate.load_seedance_config(root)
        out["seedance"] = silent_avatar._model(cfg)
    return out


def plan_clips(duration: float, models: Dict[str, dict]) -> List[dict]:
    """Fewest generations that every chosen provider can render.

    Clips are as long as the shortest provider maximum allows. A short remainder is shared with
    the previous clip so no clip falls under the shortest length Seedance offers. Each clip is one
    paid generation, so fewer clips = fewer credits.
    """
    longest = min(float(m["max_clip_seconds"]) for m in models.values())
    offered = sorted({float(d) for m in models.values() for d in (m.get("clip_durations") or []) if d <= longest})
    shortest = offered[0] if offered else min(5.0, longest)
    n_full = int(duration // longest)
    rest = round(duration - n_full * longest, 2)
    lengths = [longest] * n_full
    if rest > 0.05:
        if rest >= shortest or not lengths:
            lengths.append(rest)
        else:
            merged = lengths.pop() + rest
            lengths += [round(merged / 2, 2), round(merged - round(merged / 2, 2), 2)]
    clips, t = [], 0.0
    for i, length in enumerate(lengths, 1):
        end = round(t + length, 2) if i < len(lengths) else round(duration, 2)
        clips.append({"clip_id": f"C{i:02d}", "start_seconds": round(t, 2), "end_seconds": end})
        t = end
    return clips


def beats_for(n: int) -> List[str]:
    middle = ["intro", "demo", "selling_point", "demo", "selling_point", "demo", "transition", "selling_point"]
    return ["hook"] + middle[: max(0, n - 2)] + (["cta"] if n > 1 else [])


# --------------------------------------------------------------------------- preprocess / vision


def stage_preprocess(plan: Plan) -> dict:
    ref = plan.request.get("reference")
    if not ref:
        return {"status": "skipped", "message": "no reference video (plan uses an original structure)"}
    manifest = plan.path("reference/manifest.json")
    if manifest.exists() and validate.check_manifest(manifest, plan.root).ok:
        return {"status": "skipped", "message": "frames already extracted", "manifest": plan.rel("reference/manifest.json")}
    import extract_frames

    argv = [str(plan.root / ref["video"]), "--rights", ref["rights_basis"], "--output", str(plan.path("reference")),
            "--interval", "1", "--max-frames", "60", "--fit", "--overwrite"]
    if ref.get("rights_note"):
        argv += ["--rights-note", ref["rights_note"]]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = extract_frames.main(argv)
    if code != 0:
        raise PlanError("frame extraction failed: " + buf.getvalue().strip()[-500:])
    rep = validate.check_manifest(manifest, plan.root)
    if not rep.ok:
        raise PlanError("frame manifest invalid: " + "; ".join(rep.errors))
    return {"status": "done", "manifest": plan.rel("reference/manifest.json"), "frames": len(_read(manifest)["frames"])}


def metadata_analysis(plan: Plan, manifest: dict) -> dict:
    """Used when no vision provider is configured: records only what the manifest proves."""
    frames = manifest.get("frames", [])
    s = manifest.get("sampling", {})
    v = manifest.get("video") or manifest.get("source") or {}
    duration = float(v.get("duration_seconds") or s.get("end_seconds") or (frames[-1]["timestamp_seconds"] if frames else 1) or 1)
    w, h = v.get("display_width") or v.get("width"), v.get("display_height") or v.get("height")
    fmt = f"{w}x{h} ({'vertical' if w < h else 'horizontal' if w > h else 'square'})" if w and h else "unknown"
    interval = float(s.get("interval_seconds") or 1)
    return {
        "schema_version": "1.0", "analysis_id": plan.id, "source_manifest": plan.rel("reference/manifest.json"),
        "prompt_version": f"metadata-only@{PLANNER_VERSION}", "rights_basis": plan.request["reference"]["rights_basis"],
        "summary": {"duration_seconds": round(duration, 2), "frames_reviewed": max(1, len(frames)), "sampling_interval_seconds": interval,
                    "format": fmt, "pacing": "unknown — no vision analysis was run"},
        "shots": [{"shot_id": "R01", "approx_start_seconds": 0, "approx_end_seconds": round(duration, 2),
                   "evidence_frames": [f["index"] for f in frames] or [1],
                   "observations": [
                       {"aspect": "composition", "statement": f"Frame format is {fmt}.", "certainty": "observed", "basis": "video metadata in manifest.json"},
                       {"aspect": "timing", "statement": f"{len(frames)} frames sampled every {interval:g}s over {duration:.1f}s.", "certainty": "observed", "basis": "manifest.json sampling"},
                       {"aspect": "other", "statement": "Hook, shots, framing, background, light, motion and product handling were not analysed (no vision provider).", "certainty": "unknown", "basis": "no visual analysis performed"},
                   ]}],
        "global_observations": [],
        "unknowns": ["Audio, music and the spoken hook (frames contain no sound)", "Motion between sampled frames and exact cut timing",
                     "Anything off-frame", "All visual content of the frames (not analysed: no vision provider configured)"],
        "adaptation_plan": {"character_id": plan.request["character_id"], "borrow_structure": [f"Overall length and {fmt} format"],
                            "make_original": ["Setting, wardrobe, product, claims, script and every shot"],
                            "must_not_copy": ["The reference's script, people, faces, voices, music, logos and distinctive scenes"],
                            "script_fit_notes": "The reference's dialogue is unknown and must not be reproduced."},
    }


def stage_vision(plan: Plan) -> dict:
    """Keep a valid imported / AI analysis; otherwise write a labelled metadata-only one."""
    if not plan.request.get("reference"):
        _write(plan.path("analysis-source.json"), {"source": "none", "label": "No reference video"})
        return {"status": "skipped", "source": "none"}
    apath = plan.path("reference/analysis.json")
    src_path = plan.path("analysis-source.json")
    if apath.exists():
        rep = validate.check_analysis(apath, plan.root)
        if rep.ok:
            src = _read(src_path) if src_path.exists() else {"source": "manual_import", "label": "Imported analysis"}
            return {"status": "skipped", "source": src["source"], "warnings": rep.warnings}
        raise PlanError("reference analysis is invalid: " + "; ".join(rep.errors))
    manifest = plan.load("reference/manifest.json")
    _write(apath, metadata_analysis(plan, manifest))
    _write(src_path, {"source": "mock_metadata_only",
                      "label": "Mock (metadata only): no vision provider configured, so frame content was not analysed",
                      "reason": plan.request.get("vision_unavailable_reason") or "no vision provider configured"})
    return {"status": "done", "source": "mock_metadata_only"}


# --------------------------------------------------------------------------- hooks


def _obs(analysis: dict) -> List[Tuple[dict, dict]]:
    out = [(s, o) for s in analysis.get("shots", []) for o in s["observations"]]
    out += [({"shot_id": None, "approx_start_seconds": 0, "approx_end_seconds": analysis["summary"]["duration_seconds"]}, o)
            for o in analysis.get("global_observations", [])]
    return out


SECTIONS = {
    "scene_structure": ("timing", "transition"),
    "camera_angle": ("composition",),
    "framing": ("framing",),
    "background": ("background", "atmosphere"),
    "lighting": ("lighting",),
    "motion": ("camera_movement", "character_movement", "camera_imperfection"),
    "product_interaction": ("product", "gesture"),
    "expression": ("expression",),
    "on_screen_text": ("text_overlay",),
}

MECHANISM_RULES = [
    ("product_first", ("product",), r"\b(product|bag|bottle|item|holds?|lifts?|shows?)\b"),
    ("close_up_reveal", ("framing", "composition"), r"\b(close[\s-]?up|macro|detail)\b"),
    ("face_to_camera", ("expression", "composition", "framing"), r"\b(camera|lens|looks? (at|into)|eye contact)\b"),
    ("text_hook", ("text_overlay",), r"."),
    ("pattern_interrupt", ("camera_movement", "character_movement", "transition"), r"\b(quick|fast|sudden|whip|jump|snap|turns?|spins?)\b"),
]


def reference_hook_analysis(analysis: Optional[dict], source: str) -> dict:
    """What the frames show about the reference's hook, structure and CTA — never more."""
    if analysis is None:
        return {"evidence": "none", "source": source, "hook_mechanisms": [], "sections": {}, "warnings": ["No reference video: hooks and structure are original templates."],
                "unknowns": [], "performance_data": PERFORMANCE_NOTE}
    # Facts read from the video file (format, frame count) are not visual evidence of the hook.
    obs = [(s, o) for s, o in _obs(analysis) if not re.search(r"\b(metadata|manifest)\b", o["basis"], re.I)]
    seen = [(s, o) for s, o in obs if o["certainty"] in ("observed", "inferred") and o["aspect"] not in ("timing", "other")]
    sections = {}
    for name, aspects in SECTIONS.items():
        found = [{"shot_id": s.get("shot_id"), "statement": o["statement"], "certainty": o["certainty"], "basis": o["basis"]}
                 for s, o in obs if o["aspect"] in aspects and o["certainty"] != "unknown"]
        sections[name] = {"status": "observed" if any(f["certainty"] == "observed" for f in found) else "inferred" if found else "unknown", "findings": found}
    shots = analysis.get("shots", [])
    lengths = [s["approx_end_seconds"] - s["approx_start_seconds"] for s in shots]
    sections["pacing"] = {"status": "inferred" if len(shots) > 1 else "unknown",
                          "findings": [{"shot_id": None, "statement": f"{len(shots)} shot(s), average ≈ {sum(lengths) / max(1, len(lengths)):.1f}s; noted pacing: {analysis['summary']['pacing']}",
                                        "certainty": "inferred" if len(shots) > 1 else "unknown", "basis": "shot boundaries in the analysis"}]}
    opening = [(s, o) for s, o in seen if s.get("approx_start_seconds", 0) < 3.0]
    mechanisms = []
    for name, aspects, pattern in MECHANISM_RULES:
        ev = [o for s, o in opening if o["aspect"] in aspects and re.search(pattern, o["statement"], re.I)]
        if ev:
            mechanisms.append({"mechanism": name, "certainty": "observed" if any(o["certainty"] == "observed" for o in ev) else "inferred",
                               "evidence": [o["statement"] for o in ev][:3]})
    last = shots[-1] if shots else None
    cta = [o for o in (last or {}).get("observations", []) if o["certainty"] != "unknown" and o["aspect"] in ("gesture", "expression", "product", "text_overlay", "framing")]
    sections["cta_pattern"] = {"status": "inferred" if cta else "unknown",
                               "findings": [{"shot_id": last["shot_id"], "statement": o["statement"], "certainty": o["certainty"], "basis": o["basis"]} for o in cta]}
    warnings = []
    frames = analysis["summary"]["frames_reviewed"]
    visual = [k for k, v in sections.items() if v["status"] != "unknown"]
    evidence = "complete"
    if not seen:
        evidence = "metadata_only"
        warnings.append("Frame content was not analysed: hook mechanisms, framing, background, light, motion and CTA are unknown. Hooks are original templates, not adapted from the reference.")
    else:
        missing = [k for k in ("camera_angle", "framing", "background", "lighting", "motion", "product_interaction") if sections[k]["status"] == "unknown"]
        if missing or not opening or len(shots) < 2:
            evidence = "incomplete"
        if missing:
            warnings.append(f"No evidence for: {', '.join(missing)} — those parts of the plan are original, not adapted.")
        if not opening:
            warnings.append("Nothing observed in the first 3 s: the reference hook mechanism is unknown.")
    if frames < 8:
        evidence = "incomplete" if evidence == "complete" else evidence
        warnings.append(f"Only {frames} frame(s) were reviewed; motion and cut timing between them are unknown.")
    if analysis["summary"]["sampling_interval_seconds"] > 1.0:
        warnings.append("Frames are more than 1 s apart; fast hooks may be missed.")
    return {"evidence": evidence, "source": source, "hook_mechanisms": mechanisms,
            "sections": sections, "visual_sections_with_evidence": visual, "warnings": warnings,
            "unknowns": list(analysis.get("unknowns", [])) + ["Spoken words, music and sound of the reference"],
            "performance_data": PERFORMANCE_NOTE}


def short_name(brief: dict) -> str:
    name = re.split(r"\s+[—–-]\s+", brief["product"]["name"])[0]
    return " ".join(name.split()[:3])


def claim_teaser(brief: dict) -> Optional[Tuple[str, str]]:
    for c in brief["verified_claims"]:
        head = re.split(r"[:,(;]", c["claim"])[0].strip()
        if 2 <= nar.count_words(head) <= HOOK_MAX_WORDS:
            return head, c["claim"]
    return None


def load_hook_library(root: Path) -> Tuple[Optional[dict], List[str]]:
    path = root / "config" / "hook-library.json"
    if not path.exists():
        return None, []
    lib = _read(path)
    errs = validate.schema_check(lib, "hook-library.schema.json", "config/hook-library.json", root).errors
    return (None, errs) if errs else (lib, [])


BUILTIN_HOOKS = {
    "id": [
        ("claim_teaser", "benefit_lead", "{claim}!"),
        ("curiosity", "curiosity", "Coba lihat {product}."),
        ("question", "direct_question", "Udah kenal {product}?"),
        ("reveal", "product_first", "Ini dia {product}!"),
    ],
    "en": [
        ("claim_teaser", "benefit_lead", "{claim}!"),
        ("curiosity", "curiosity", "Take a look at {product}."),
        ("question", "direct_question", "Have you seen {product}?"),
        ("reveal", "product_first", "Meet the {product}!"),
    ],
}
# Which reference hook mechanisms each hook pattern adapts (structure only).
ADAPTS = {"benefit_lead": {"text_hook", "product_first"}, "product_first": {"product_first", "close_up_reveal"},
          "direct_question": {"face_to_camera"}, "curiosity": {"close_up_reveal", "pattern_interrupt"}}


def hook_candidates(brief: dict, ref: dict, library: Optional[dict], language: str) -> List[dict]:
    product = short_name(brief)
    teaser = claim_teaser(brief)
    lang = "id" if language.startswith("id") else "en"
    pool: List[dict] = []
    for h in (library or {}).get("hooks", []):
        if h.get("language", lang)[:2] != lang:
            continue
        if "{claim}" in h["template"] and not teaser:
            continue
        pool.append({"source": f"hook_library:{h['hook_id']}", "pattern": h.get("pattern", h["hook_id"]), "mechanism": h["mechanism"], "template": h["template"]})
    for pattern, mech, tpl in BUILTIN_HOOKS[lang]:
        if "{claim}" in tpl and not teaser:
            continue
        pool.append({"source": "built_in_pattern", "pattern": pattern, "mechanism": mech, "template": tpl})
    seen_mechs = {m["mechanism"] for m in ref.get("hook_mechanisms", [])}
    out = []
    for p in pool:
        text = p["template"].replace("{product}", product).replace("{claim}", teaser[0] if teaser else "")
        text = text[:1].upper() + text[1:]
        claim = teaser[1] if teaser and "{claim}" in p["template"] else None
        words = nar.count_words(text)
        adapted = sorted(seen_mechs & ADAPTS.get(p["mechanism"], set()))
        score = {
            "lands_in_3_seconds": 30 if VO_EDGE + nar.estimate_seconds(text, language) <= nar.HOOK_SECONDS else 0,
            "names_product_or_verified_claim": 25 if (product.lower() in text.lower() or claim) else 0,
            "backed_by_verified_claim": 20 if claim else 0,
            "adapts_reference_mechanism": 15 if adapted else 0,
            "from_user_hook_library": 10 if p["source"].startswith("hook_library") else 0,
        }
        out.append({**p, "text": text, "words": words, "claim_used": claim, "adapts_reference": adapted,
                    "fit_score": sum(score.values()), "score_breakdown": score})
    unique, texts = [], set()
    for c in sorted(out, key=lambda c: -c["fit_score"]):
        if c["text"].lower() not in texts and c["words"] <= HOOK_MAX_WORDS + 1:
            unique.append(c)
            texts.add(c["text"].lower())
    picked: List[dict] = []
    for c in unique:  # three different mechanisms where possible
        if len(picked) < 3 and c["mechanism"] not in {p["mechanism"] for p in picked}:
            picked.append(c)
    picked += [c for c in unique if c not in picked][: 3 - len(picked)]
    for i, c in enumerate(picked, 1):
        c["hook_id"] = f"H{i}"
    return picked


def _creative(plan: Plan) -> dict:
    p = plan.path("creative.json")
    return _read(p) if p.exists() else {}


def stage_hooks(plan: Plan) -> dict:
    brief = plan.brief()
    analysis = _read(plan.path("reference/analysis.json")) if plan.path("reference/analysis.json").exists() else None
    src = _read(plan.path("analysis-source.json")) if plan.path("analysis-source.json").exists() else {"source": "none"}
    ref = reference_hook_analysis(analysis, src["source"])
    library, lib_errors = load_hook_library(plan.root)
    language = plan.request["language"]
    creative = _creative(plan)
    if creative.get("hook_candidates"):
        cands = []
        for i, h in enumerate(creative["hook_candidates"][:3], 1):
            text = h["text"].strip()
            cands.append({"hook_id": f"H{i}", "source": creative.get("source", "anthropic"), "pattern": h.get("pattern", "ai"), "mechanism": h.get("mechanism", "unknown"),
                          "text": text, "words": nar.count_words(text), "claim_used": h.get("claim_used"), "adapts_reference": h.get("adapts_reference", []),
                          "rationale": h.get("rationale", ""), "fit_score": None, "score_breakdown": {}})
        idx = int(creative.get("selected_index", 0))
        selected = cands[min(max(idx, 0), len(cands) - 1)]
        reason = creative.get("selection_reason", "Selected by the configured Claude model.")
        creative_source = creative.get("source", "anthropic")
    else:
        cands = hook_candidates(brief, ref, library, language)
        selected = cands[0]
        b = selected["score_breakdown"]
        reason = ("Highest rule-based fit score (" + ", ".join(k.replace("_", " ") for k, v in b.items() if v) +
                  "). This is a transparent checklist, not a prediction of views or sales.")
        creative_source = "template"
    out = {"reference_hook_analysis": ref, "hook_library": {"present": library is not None, "path": "config/hook-library.json" if library else None, "errors": lib_errors},
           "candidates": cands, "selected_hook_id": selected["hook_id"], "selected_hook": selected["text"], "selection_reason": reason,
           "creative_source": creative_source}
    _write(plan.path("hook-strategy.json"), out)
    return {"status": "done", "selected": selected["text"], "evidence": ref["evidence"]}


# --------------------------------------------------------------------------- adaptation


def stage_adaptation(plan: Plan) -> dict:
    hooks = plan.load("hook-strategy.json")
    brief = plan.brief()
    analysis = _read(plan.path("reference/analysis.json")) if plan.path("reference/analysis.json").exists() else None
    ref = hooks["reference_hook_analysis"]
    patterns = []
    for m in ref["hook_mechanisms"]:
        patterns.append({"pattern": f"Opening mechanism: {m['mechanism'].replace('_', ' ')}", "certainty": m["certainty"], "evidence": m["evidence"],
                         "adapted_as": f"Hook “{hooks['selected_hook']}” over an original opening shot of the product"})
    for key in ("framing", "camera_angle", "pacing", "cta_pattern"):
        sec = ref.get("sections", {}).get(key)
        if sec and sec["status"] != "unknown":
            patterns.append({"pattern": f"{key.replace('_', ' ').capitalize()}: {sec['findings'][0]['statement']}", "certainty": sec["status"],
                             "evidence": [f["basis"] for f in sec["findings"]][:2], "adapted_as": "Same kind of beat, new setting, avatar and product"})
    plan_ad = (analysis or {}).get("adaptation_plan", {})
    concept = {
        "title": f"{short_name(brief)}: {hooks['selected_hook'].rstrip('.!?')}",
        "angle": brief["campaign"].get("concept_direction") or f"Silent creator demo of {short_name(brief)} with a separate Indonesian voice-over",
        "hook": hooks["selected_hook"],
        "key_message": brief["verified_claims"][0]["claim"] if brief["verified_claims"] else brief["product"]["description"],
        "target_audience": brief["target_audience"]["description"],
        "alternatives_considered": [c["text"] for c in hooks["candidates"] if c["hook_id"] != hooks["selected_hook_id"]],
    }
    out = {"concept": concept, "reusable_patterns": patterns,
           "borrowed_structure": plan_ad.get("borrow_structure", []) if ref["evidence"] != "metadata_only" else [],
           "made_original": plan_ad.get("make_original", []) + ["Setting, wardrobe (avatar's own), product, claims, narration and every shot"],
           "must_not_copy": plan_ad.get("must_not_copy", ["The reference's script, people, faces, voices, music, logos and distinctive scenes"]),
           "note": "Only structure is adapted. Nothing visual is borrowed when the reference evidence is metadata-only." if ref["evidence"] == "metadata_only" else
                   "Only structure is adapted; setting, people, words and music are original."}
    _write(plan.path("concept.json"), out)
    return {"status": "done", "patterns": len(patterns)}


# --------------------------------------------------------------------------- voice-over


def _spoken_claim(claim: str) -> str:
    t = re.sub(r"\s*\(([^)]*)\)", r" \1", claim)
    t = " ".join(t.replace(":", ",").split())
    return t if t[-1:] in ".!?" else t + "."


def plan_narration(lines: List[str], clips: List[dict], language: str, opening: int = 1) -> Tuple[List[List[str]], List[str]]:
    """Share sentences over clips: the first `opening` lines (hook, intro) open clip 1 and the
    last line (CTA) closes the last clip. Every other sentence goes, longest first, into the clip
    with the fewest sentences that still has room (the hook and CTA clips only as a fallback), so
    as few sentences as possible are dropped and no clip stays silent while another is crowded.
    Inside a clip the brief's order is kept. A sentence is never split or overfills a window."""
    rate = nar.rate_for(language)
    n = len(clips)
    windows = [int((c["end_seconds"] - c["start_seconds"] - 2 * VO_EDGE) * rate) for c in clips]
    segs: List[List[Tuple[int, str]]] = [[] for _ in clips]
    used = [0] * n
    dropped: List[str] = []

    def put(i: int, j: int, line: str) -> None:
        segs[i].append((j, line))
        used[i] += nar.count_words(line)

    body = list(enumerate(lines))
    cta = body.pop() if n > 1 and body else None
    if cta:
        used[-1] += nar.count_words(cta[1])  # reserve the CTA's room in the last clip
    for j, line in body[:opening]:
        if used[0] + nar.count_words(line) <= windows[0]:
            put(0, j, line)
        else:
            dropped.append(line)
    primary = list(range(1, n - 1)) if n > 2 else list(range(n))
    fallback = [i for i in (0, n - 1) if i not in primary]
    for j, line in sorted(body[opening:], key=lambda x: -nar.count_words(x[1])):
        w = nar.count_words(line)
        for group in (primary, fallback):
            fits = [i for i in group if used[i] + w <= windows[i]]
            if fits:
                put(min(fits, key=lambda i: (len(segs[i]), used[i] - windows[i], i)), j, line)
                break
        else:
            dropped.append(line)
    if cta:
        if used[-1] <= windows[-1]:
            segs[-1].append(cta)
        else:
            dropped.append(cta[1])
    return [[line for _, line in sorted(s)] for s in segs], dropped


# One word each: room for it is reserved when the narration is fitted to the clips.
TRANSITIONS = {"id": ["Pertama,", "Terus,", "Plus,", "Juga,", "Lalu,", "Dan,"], "en": ["First,", "Then,", "Plus,", "Also,", "Next,", "And,"]}
SLOT = "\u2063"  # placeholder word for the transition while fitting
DELIVERY = {"hook": "Bright and curious; quick hook, short pause after it", "intro": "Friendly, introducing the product",
            "demo": "Conversational, matching what she shows", "selling_point": "Clear and matter-of-fact; even pace on numbers",
            "transition": "Light and natural", "cta": "Warm and inviting; small pause before the call to action"}


def stage_voiceover(plan: Plan) -> dict:
    hooks = plan.load("hook-strategy.json")
    brief = plan.brief()
    language = plan.request["language"]
    lang = "id" if language.startswith("id") else "en"
    models = provider_models(plan.root, plan.request["providers"])
    clips = plan_clips(float(plan.request["duration_seconds"]), models)
    beats = beats_for(len(clips))
    creative = _creative(plan)
    product = short_name(brief)
    verified = [c["claim"] for c in brief["verified_claims"]]
    notes: List[str] = []
    if creative.get("voiceover_segments"):
        segs_text = [s.strip() for s in creative["voiceover_segments"]][: len(clips)]
        segs_text += [""] * (len(clips) - len(segs_text))
        claims_used = [c for c in creative.get("claims_used", []) if c]
        source = creative.get("source", "anthropic")
    else:
        hook = hooks["selected_hook"]
        lines = [hook]
        if product.lower() not in hook.lower():
            lines.append(f"Kenalin, {product}." if lang == "id" else f"Meet the {product}.")
        teaser = hooks["candidates"][[c["hook_id"] for c in hooks["candidates"]].index(hooks["selected_hook_id"])].get("claim_used")
        claim_lines = [(f"{SLOT} {_spoken_claim(c)}", c) for c in verified if c != teaser]
        lines += [l for l, _ in claim_lines]
        cta = brief["campaign"]["cta"].strip().rstrip(".!") + ("!" if lang == "en" else ", ya!")
        lines.append(cta)
        segs, dropped = plan_narration(lines, clips, language, opening=2 if len(lines) > 2 and product.lower() not in hook.lower() else 1)
        # Transition words follow the final order, so "Pertama," is always the first selling point.
        bare = {l for l, _ in claim_lines}
        k = 0
        words_ = TRANSITIONS[lang]
        for seg in segs:
            for n, line in enumerate(seg):
                if line in bare:
                    word = words_[0] if k == 0 else words_[1 + (k - 1) % (len(words_) - 1)]
                    rest = line[len(SLOT) + 1:]
                    seg[n] = f"{word} {rest[:1].lower()}{rest[1:]}"
                    k += 1
        segs_text = [" ".join(s) for s in segs]
        placed = {l for s in segs for l in s}
        tail = lambda l: l[len(SLOT) + 1:]  # noqa: E731
        claims_used = [c for l, c in claim_lines if any(x.endswith(tail(l)[:1].lower() + tail(l)[1:]) for x in placed)] + ([teaser] if teaser else [])
        if dropped:
            notes.append("Left out to fit the timing: " + " ".join(x.replace(SLOT + " ", "") for x in dropped))
        notes.append("Template narration: numbers are written as in the brief; read them as they are spoken.")
        if not verified:
            notes.append("The brief has no verified claims, so the narration has no selling points. Add claims with a source to the brief.")
        source = "template"
    segments = []
    for c, beat, text in zip(clips, beats, segs_text):
        segments.append({"clip_id": c["clip_id"], "beat": beat, "start_seconds": round(c["start_seconds"] + VO_EDGE, 2),
                         "end_seconds": round(c["end_seconds"] - VO_EDGE, 2), "text": text,
                         "delivery_style": DELIVERY[beat], "estimated_seconds": nar.estimate_seconds(text, language)})
    script = " ".join(s["text"] for s in segments if s["text"])
    _write(plan.path("voiceover.json"), {"language": language, "source": source, "clip_plan": clips, "segments": segments,
                                         "script": script, "claims_used": claims_used, "notes": notes,
                                         "words": nar.count_words(script), "estimated_seconds": nar.estimate_seconds(script, language)})
    return {"status": "done", "segments": len(segments), "words": nar.count_words(script)}


# --------------------------------------------------------------------------- storyboard


SHOT_LIBRARY = {
    "hook": ("eye level, phone on a tripod", "Medium close-up, chest up, product held at chest height",
             "She lifts the product into frame and pauses so its front faces the lens", "Curious raised eyebrows, then a warm closed-mouth smile"),
    "intro": ("eye level", "Medium shot, head to mid-thigh",
              "She holds the product at her side, then brings it forward to show the whole shape", "Relaxed, natural half-smile"),
    "demo": ("slightly below eye level", "Medium-full shot, head to knees",
             "She demonstrates: {feature}", "Easy, pleased closed-mouth smile; glances at the product while she handles it"),
    "selling_point": ("eye level, close", "Close-up, chest to hips, product centred",
                      "She turns the product slowly to show the detail behind: {feature}", "Focused and calm, soft smile, eyes on the product"),
    "transition": ("eye level", "Medium shot",
                   "She makes a small quarter turn so the product is seen from the side, then back to the front", "Light, relaxed smile"),
    "cta": ("eye level", "Medium shot, head to mid-thigh, product facing the lens",
            "She settles into a relaxed pose with one hand on the product and holds it for the final second", "Warm, confident closed-mouth smile into the lens"),
}


def stage_storyboard(plan: Plan) -> dict:
    vo = plan.load("voiceover.json")
    brief = plan.brief()
    character = plan.character()
    creative = _creative(plan)
    features = brief["product"]["key_features"] or [brief["product"]["description"]]
    product = short_name(brief)
    background = "a bright, uncluttered room with a plain light wall (original setting, not the reference's)"
    lighting = "soft natural daylight from the left"
    wardrobe = (character.get("styling_rules") or {}).get("default_wardrobe") or []
    direction = creative.get("clip_direction") or []
    clips = []
    f = 0
    for i, (c, seg) in enumerate(zip(vo["clip_plan"], vo["segments"])):
        beat = seg["beat"]
        angle, framing, action, expression = SHOT_LIBRARY[beat]
        if "{feature}" in action:
            action = action.replace("{feature}", silent_avatar._clean(features[f % len(features)]).rstrip("."))
            f += 1
        length = round(c["end_seconds"] - c["start_seconds"], 2)
        a1, a2 = round(length * 0.4, 1), round(length * 0.8, 1)
        timed = f"0–{a1:g} s: {action}. {a1:g}–{a2:g} s: she holds the product steady so it reads clearly. {a2:g}–{length:g} s: she glances from the product to the lens"
        d = direction[i] if i < len(direction) else {}
        clip = {
            "clip_id": c["clip_id"], "beat": beat, "start_seconds": c["start_seconds"], "end_seconds": c["end_seconds"],
            "camera_angle": d.get("camera_angle", angle), "framing": d.get("framing", framing),
            "background": d.get("background", background), "lighting": d.get("lighting", lighting),
            "avatar_expression": d.get("avatar_expression", expression),
            "gestures": d.get("gestures", "Relaxed shoulders; fingers wrap the handle or edge of the product with real contact; one hand action at a time"),
            "product_interaction": d.get("product_interaction", f"{action}; keep {product}'s shape, colour and details exactly as in the product photo"),
            "avatar_action": d.get("avatar_action", timed),
            "camera_direction": d.get("camera_direction", f"Static phone framing at {angle}, very light handheld sway, one continuous take"),
            "first_frame": d.get("first_frame", f"{framing}; the avatar ({plan.request['character_id']}) in her own wardrobe holding {product} as at 0 s; made only from her reference images and the product photo"),
            "motion_notes": list(silent_avatar.SILENT_MOTION),
            "continuity": ([] if i == 0 else ["Same face, hair and accessories", ", ".join(wardrobe) or "Same wardrobe as the reference images",
                                               f"Same {product}, colour and strap/handle set-up", "Same setting and light direction"]),
        }
        clip["visual_prompt"] = d.get("visual_prompt") or (
            f"{clip['framing']}, {clip['camera_angle']}, in {clip['background']}, {clip['lighting']}. {clip['product_interaction']}")
        clip["voiceover"] = {k: seg[k] for k in ("text", "start_seconds", "end_seconds", "delivery_style")}
        clips.append(clip)
    purposes = {"hook": "hook", "intro": "demo", "demo": "demo", "selling_point": "benefit", "transition": "other", "cta": "cta"}
    shots = [{
        "shot_id": f"S{i + 1:02d}", "clip_id": c["clip_id"], "start_seconds": c["start_seconds"], "end_seconds": c["end_seconds"],
        "purpose": purposes[c["beat"]], "setting": c["background"], "lighting": c["lighting"], "framing": c["framing"],
        "camera_movement": c["camera_direction"], "action": c["avatar_action"], "gestures": c["gestures"],
        "facial_expression": c["avatar_expression"], "dialogue": None,
        "on_screen_text": f"{brief['campaign']['cta']} (added in editing)" if c["beat"] == "cta" else None,
        "product_visibility": c["product_interaction"], "transition_out": "End" if i == len(clips) - 1 else "Cut to next clip",
    } for i, c in enumerate(clips)]
    _write(plan.path("storyboard.json"), {"clips": clips, "storyboard": shots, "source": "anthropic" if direction else "template"})
    return {"status": "done", "clips": len(clips)}


# --------------------------------------------------------------------------- compile


def stage_compile(plan: Plan) -> dict:
    sb = plan.load("storyboard.json")
    vo = plan.load("voiceover.json")
    concept = plan.load("concept.json")["concept"]
    brief = plan.brief()
    character = plan.character()
    cid = character["character_id"]
    close_up, front = silent_avatar.character_refs(character)
    char_rights = silent_avatar._rights_for_character(character)
    is_sample = brief["is_sample"]
    prod_rights = "internal_test_only" if is_sample else plan.request.get("product_image_rights", "owned")
    assets = [{"path": p, "kind": "character_reference", "character_id": cid, "rights_basis": "internal_test_only" if is_sample else char_rights}
              for p in close_up[:1] + front[:1]]
    assets += [{"path": p, "kind": "product_image", "character_id": None, "rights_basis": prod_rights} for p in brief["product_images"][:1]]
    providers = plan.request["providers"]
    production = {
        "schema_version": "1.1", "job_id": plan.id, "mode": "reference_guided" if plan.request.get("reference") else "original",
        "performance_mode": nar.SILENT_MODE, "video_provider": providers[0],
        "audio_strategy": {**nar.DEFAULT_AUDIO_STRATEGY, "language": vo["language"]},
        "character_id": cid, "brief": plan.request["brief"],
        "reference_video_manifest": plan.rel("reference/manifest.json") if plan.request.get("reference") else None,
        "duration_seconds": plan.request["duration_seconds"], "aspect_ratio": plan.request["aspect_ratio"],
        "visual_style": brief["deliverable"]["visual_style"],
        "prompt_versions": {"affiliate-planner": PLANNER_VERSION},
        "concept": concept, "script": vo["script"], "claims_used": vo["claims_used"],
        "storyboard": sb["storyboard"], "clips": sb["clips"],
        "character_consistency": list(character.get("identity_consistency_instructions") or []) + [
            f"Use only {cid}'s reference images ({', '.join(close_up[:1] + front[:1])}); never another character's, and never the profile's 'other' images."],
        "flow_prompts": [], "seedance_prompts": [], "continuity": [], "reference_assets": assets,
        "quality_checks": default_quality_checks(is_sample=is_sample, performance_mode=nar.SILENT_MODE),
        "status": "DRAFT", "human_review": {"required": True, "reviewer": None, "approved_on": None,
                                            "notes": "Plan generated automatically; a person still renders, reviews and approves before any delivery."},
    }
    prod_path = plan.path("production.json")
    _write(prod_path, production)
    r = silent_avatar.run(prod_path, providers, plan.path("exports"), set_status=True, root=plan.root)
    _write(plan.path("compile.json"), r)
    if not r["valid"]:
        raise PlanError("compiled plan is invalid: " + "; ".join(r["errors"][:6]))
    return {"status": "done", "ready": r["ready"], "exports": len(r["exports"])}


# --------------------------------------------------------------------------- validate (credit optimization)


def _check(cid: str, label: str, problems: List[str], warn: Sequence[str] = ()) -> dict:
    status = "fail" if problems else "warn" if warn else "pass"
    return {"check_id": cid, "label": label, "status": status, "details": list(problems) + list(warn)}


def stage_validate(plan: Plan) -> dict:
    p = plan.load("production.json")
    brief = plan.brief()
    root = plan.root
    structural = validate.check_production(plan.path("production.json"), root=root)
    ready = validate.check_production(plan.path("production.json"), check_ready=True, root=root)
    errs = structural.errors
    by = lambda words: [e for e in errs + structural.warnings if any(w in e for w in words)]  # noqa: E731
    clips = p["clips"]
    duration = float(p["duration_seconds"])
    checks = []

    checks.append(_check("V01", "Output JSON is valid against the schemas", [e for e in errs if "schema" in e.lower() or ": " in e and "production.json:" in e]))
    cover = []
    if not clips or abs(clips[0]["start_seconds"]) > 0.05 or abs(clips[-1]["end_seconds"] - duration) > 0.05:
        cover.append(f"timeline does not run exactly 0–{duration:g} s")
    cover += by(["gap", "overlap", "ends at"])
    if float(plan.request["duration_seconds"]) != duration:
        cover.append("duration differs from the request")
    checks.append(_check("V02", f"Exact duration ({duration:g} s) and complete timeline coverage", cover))

    ids = []
    cid = plan.request["character_id"]
    if p["character_id"] != cid:
        ids.append(f"production character {p['character_id']} ≠ requested {cid}")
    for a in p["reference_assets"]:
        if a["kind"] == "character_reference" and (a["character_id"] != cid or not a["path"].startswith(f"characters/{cid}/")):
            ids.append(f"{a['path']} is not {cid}'s")
    product_img = (brief["product_images"] or [None])[0]
    for c in p["flow_prompts"]:
        chars = [x for x in c["ingredients"] if x.startswith("characters/")]
        if any(not x.startswith(f"characters/{cid}/") for x in chars):
            ids.append(f"flow {c['clip_id']} uses another character's image")
        if product_img and product_img not in c["ingredients"]:
            ids.append(f"flow {c['clip_id']} does not attach the product image {product_img}")
    for key in ("flow_prompts", "seedance_prompts"):
        models = {c["model_id"] for c in p[key]}
        if len(models) > 1:
            ids.append(f"{key} mixes models {sorted(models)}")
    checks.append(_check("V03", "Consistent avatar and product IDs in every clip", ids))

    cap_err = by(["max_clip_seconds", "not configured", "exceeds the configured limit", "is not in config", "disabled"])
    cap_warn = [w for w in structural.warnings if "not one of the offered lengths" in w or "unverified" in w]
    checks.append(_check("V04", "Provider capability settings respected", cap_err, cap_warn))

    cam = [f"{c['clip_id']}: “{m.group(0)}” in camera direction — a static phone framing is cheaper and more reliable"
           for c in clips for m in [CAMERA_ACTIONS.search(c["camera_direction"] + " " + c.get("camera_angle", ""))] if m]
    checks.append(_check("V05", "No unnecessary camera actions", [], cam))

    cx = []
    for c in clips:
        beats = len(re.findall(r"\d+(?:\.\d+)?\s*[–-]\s*\d+(?:\.\d+)?\s*s\s*:", c["avatar_action"]))
        if beats > 3:
            cx.append(f"{c['clip_id']}: {beats} timed actions in one generation (keep ≤ 3)")
        if nar.count_words(c["avatar_action"]) > 70:
            cx.append(f"{c['clip_id']}: action direction is {nar.count_words(c['avatar_action'])} words (keep ≤ 70)")
    checks.append(_check("V06", "Clip complexity kept low (fewer failed takes)", [], cx))

    narr = by(["narration", "hook", "CTA", "voiceover", "script must be"])
    checks.append(_check("V07", "Narration length and timing", [e for e in narr if e in errs] + [e for e in ready.errors if "hook" in e or "CTA" in e],
                         [w for w in narr if w not in errs]))

    verified = {c["claim"] for c in brief["verified_claims"]}
    claims = [f"claims_used has {c!r}, which is not a verified claim" for c in p.get("claims_used", []) if c not in verified]
    claims += by(["not backed by a verified claim", "CLAIM NEEDED", "prohibited claim"])
    checks.append(_check("V08", "Only verified product claims", [x for x in claims if x in errs or "claims_used" in x], [x for x in claims if x not in errs and "claims_used" not in x]))

    speech = by(["asks for", "quoted line", "contains narration text", "has dialogue", "avatar_speaks", "lip_sync"])
    checks.append(_check("V09", "Silent avatar: no speech instructions in any visual prompt", speech))

    sd_dur = provider_models(root, ["seedance"]).get("seedance", {}).get("clip_durations") if "seedance" in plan.request["providers"] else None
    credits = {}
    for prov, key in (("seedance", "seedance_prompts"), ("google_flow", "flow_prompts")):
        if p[key]:
            lengths = [round(c["end_seconds"] - c["start_seconds"], 2) for c in p[key]]
            credits[prov] = {"generations": len(lengths), "clip_seconds": lengths,
                             "render_and_trim": [l for l in lengths if prov == "seedance" and sd_dur and not any(abs(l - d) <= 0.05 for d in sd_dur)]}
    readiness = {}
    for prov in plan.request["providers"]:
        tmp = plan.path(f".ready-{prov}.json")
        _write(tmp, {**p, "video_provider": prov})
        try:
            r = validate.check_production(tmp, check_ready=True, root=root)
        finally:
            tmp.unlink(missing_ok=True)
        readiness[prov] = {"ready": r.ok, "blockers": r.errors}
    others = [e for e in errs if not any(e in c["details"] for c in checks)]
    out = {"valid": structural.ok and not any(c["status"] == "fail" for c in checks), "render_ready": ready.ok, "readiness": readiness,
           "checks": checks, "errors": errs, "other_errors": others, "warnings": structural.warnings, "ready_errors": ready.errors,
           "credit_plan": {"per_provider": credits, "note": "One generation per clip and provider at minimum; retries add more. "
                                                           "No money or credit cost is estimated because per-generation prices are not configured."}}
    _write(plan.path("validation.json"), out)
    return {"status": "done", "valid": out["valid"], "failed": [c["check_id"] for c in checks if c["status"] == "fail"]}


# --------------------------------------------------------------------------- results


def stage_results(plan: Plan) -> dict:
    p = plan.load("production.json")
    hooks = plan.load("hook-strategy.json")
    concept = plan.load("concept.json")
    vo = plan.load("voiceover.json")
    val = plan.load("validation.json")
    src = _read(plan.path("analysis-source.json")) if plan.path("analysis-source.json").exists() else {"source": "none", "label": "No reference video"}
    images = _read(plan.path("exports/seedance-first-frames.json"))["prompts"] if plan.path("exports/seedance-first-frames.json").exists() else []
    brief = plan.brief()
    by_clip = {c["clip_id"]: c for c in p["clips"]}
    common = {"plan_id": plan.id, "character_id": p["character_id"], "product": brief["product"]["name"], "aspect_ratio": p["aspect_ratio"],
              "duration_seconds": p["duration_seconds"], "performance_mode": p["performance_mode"],
              "format_note": "JSON export of AI Creative Studio. It is not a Seedance or Google Flow upload format: paste each prompt into the provider's web UI by hand."}
    seedance = {**common, "provider": "seedance", "clips": [{
        "clip_id": c["clip_id"], "start_seconds": c["start_seconds"], "end_seconds": c["end_seconds"], "model_id": c["model_id"],
        "generation_mode": c["generation_mode"], "first_frame": {"save_as": c["first_frame"], "requirements": by_clip[c["clip_id"]]["first_frame"],
                                                                  "image_prompt": next((i["prompt"] for i in images if i["clip_id"] == c["clip_id"]), None)},
        "motion_prompt": c["prompt"], "motion_notes": c["motion"], "camera": c["camera"], "avoid": c["avoid"], "continuity": by_clip[c["clip_id"]]["continuity"],
        "notes": c["notes"]} for c in p["seedance_prompts"]]} if p["seedance_prompts"] else None
    flow = {**common, "provider": "google_flow", "clips": [{
        "clip_id": c["clip_id"], "start_seconds": c["start_seconds"], "end_seconds": c["end_seconds"], "model_id": c["model_id"],
        "generation_mode": c["generation_mode"], "upload_in_order": c["ingredients"], "prompt": c["prompt"], "avoid": c["avoid"],
        "continuity_from": c["continuity_from"], "continuity": by_clip[c["clip_id"]]["continuity"], "notes": c["notes"]} for c in p["flow_prompts"]]} if p["flow_prompts"] else None
    voice = {**common, "language": vo["language"], "source": vo["source"], "script": vo["script"], "words": vo["words"],
             "estimated_seconds": vo["estimated_seconds"], "claims_used": vo["claims_used"], "notes": vo["notes"],
             "segments": [{**s, "start_timecode": nar.timecode(s["start_seconds"]), "end_timecode": nar.timecode(s["end_seconds"])} for s in vo["segments"]],
             "recording": "Record it yourself or use an optional external TTS tool with a stock or licensed voice (no clones of real people); mix with tools/assemble.py --voiceover … --clip-audio mute."}
    packages = {}
    for name, data in (("seedance-package.json", seedance), ("google-flow-package.json", flow), ("voiceover-package.json", voice)):
        if data is not None:
            _write(plan.path(f"exports/{name}"), data)
            packages[name.split("-package")[0].replace("-", "_")] = plan.rel(f"exports/{name}")
    export = {
        "schema_version": "1.0", "plan_id": plan.id, "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "planner_version": PLANNER_VERSION, "status": p["status"],
        "sources": {"reference_analysis": src, "creative": hooks["creative_source"], "hook_library": hooks["hook_library"]["present"],
                    "rendering": "Rendering is manual: nothing has been rendered and no paid video API was called"},
        "inputs": {k: plan.request[k] for k in ("character_id", "brief", "duration_seconds", "aspect_ratio", "language", "providers", "reference")},
        "reference_analysis": hooks["reference_hook_analysis"],
        "hook_strategy": {k: hooks[k] for k in ("candidates", "selected_hook_id", "selected_hook", "selection_reason")},
        "concept": concept, "voiceover": voice,
        "storyboard": [{k: c[k] for k in ("clip_id", "beat", "start_seconds", "end_seconds", "camera_angle", "framing", "background", "lighting",
                                          "avatar_expression", "gestures", "product_interaction", "avatar_action", "camera_direction", "first_frame",
                                          "motion_notes", "continuity", "visual_prompt")} for c in p["clips"]],
        "packages": {"seedance": seedance, "google_flow": flow, "files": packages,
                     "markdown": [plan.rel(f"exports/{n}") for n in ("google-flow-prompts.md", "seedance-prompts.md", "narration-script.md") if plan.path(f"exports/{n}").exists()]},
        "validation": val,
        "production": plan.rel("production.json"),
    }
    rep = validate.schema_check(export, "affiliate-plan.schema.json", "affiliate-plan.json", plan.root)
    if rep.errors:
        raise PlanError("export does not match schemas/affiliate-plan.schema.json: " + "; ".join(rep.errors[:5]))
    _write(plan.path("affiliate-plan.json"), export)
    return {"status": "done", "export": plan.rel("affiliate-plan.json"), "valid": val["valid"], "render_ready": val["render_ready"]}


RUNNERS = {"preprocess": stage_preprocess, "vision": stage_vision, "hooks": stage_hooks, "adaptation": stage_adaptation,
           "voiceover": stage_voiceover, "storyboard": stage_storyboard, "compile": stage_compile, "validate": stage_validate,
           "results": stage_results}


def run_stage(name: str, folder: Path, root: Path = validate.REPO_ROOT) -> dict:
    if name not in RUNNERS:
        raise PlanError(f"unknown stage {name!r}; stages: {', '.join(STAGES)}")
    return {"stage": name, **RUNNERS[name](Plan(folder, root))}


def run_all(folder: Path, root: Path = validate.REPO_ROOT) -> List[dict]:
    return [run_stage(s, folder, root) for s in STAGES]


def creative_prompt(folder: Path, root: Path = validate.REPO_ROOT) -> str:
    """The Claude prompt for the creative stages (anthropic or manual mode), filled for this plan."""
    plan = Plan(folder, root)
    text = (root / "prompts" / "affiliate-creative.md").read_text(encoding="utf-8")
    body = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
    body = body[body.find("\n---\n") + 5:] if "\n---\n" in body else body
    models = provider_models(root, plan.request["providers"])
    clips = plan_clips(float(plan.request["duration_seconds"]), models)
    hooks = _read(plan.path("hook-strategy.json")) if plan.path("hook-strategy.json").exists() else None
    values = {
        "BRIEF": json.dumps(plan.brief(), indent=2, ensure_ascii=False),
        "CHARACTER": json.dumps(plan.character(), indent=2, ensure_ascii=False),
        "CLIP_PLAN": json.dumps([{**c, "beat": b} for c, b in zip(clips, beats_for(len(clips)))], indent=2),
        "REFERENCE_HOOK_ANALYSIS": json.dumps(hooks["reference_hook_analysis"] if hooks else reference_hook_analysis(
            _read(plan.path("reference/analysis.json")) if plan.path("reference/analysis.json").exists() else None, "unknown"), indent=2, ensure_ascii=False),
        "DURATION_SECONDS": str(plan.request["duration_seconds"]),
    }
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: values.get(m.group(1), m.group(0)), body).strip()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("--plan", required=True)
    n.add_argument("--character", required=True)
    n.add_argument("--brief", required=True)
    n.add_argument("--duration", type=float, required=True)
    n.add_argument("--reference", default=None)
    n.add_argument("--rights", default=None)
    n.add_argument("--rights-note", default="")
    n.add_argument("--providers", default="seedance,google_flow")
    n.add_argument("--product-image-rights", default="owned")
    r = sub.add_parser("run")
    r.add_argument("folder", type=Path)
    s = sub.add_parser("stage")
    s.add_argument("name", choices=STAGES)
    s.add_argument("folder", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "new":
            folder = new_plan(args.plan, args.character, args.brief, args.duration, reference=args.reference, rights=args.rights,
                              rights_note=args.rights_note, providers=[x for x in args.providers.split(",") if x],
                              product_image_rights=args.product_image_rights)
            print(f"Created {_rel(folder, validate.REPO_ROOT)}/request.json — next: python3 tools/affiliate_plan.py run {_rel(folder, validate.REPO_ROOT)}")
            return 0
        results = run_all(args.folder) if args.cmd == "run" else [run_stage(args.name, args.folder)]
    except PlanError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for res in results:
        print(f"[{res['status']}] {res['stage']}: " + ", ".join(f"{k}={v}" for k, v in res.items() if k not in ("stage", "status")))
    last = results[-1]
    if last["stage"] == "results":
        print(f"Plan: {last['export']} · valid={last['valid']} · render_ready={last['render_ready']} · nothing has been rendered")
    return 0


if __name__ == "__main__":
    sys.exit(main())
