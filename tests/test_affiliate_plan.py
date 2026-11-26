"""AI Affiliate Studio planner (tools/affiliate_plan.py): 30/40/50 s plans, Female 02 + cream
handbag, silent avatar, separate narration, Seedance / Google Flow packages, missing vision
provider, unverified claims and incomplete reference evidence."""

from __future__ import annotations

import json
import os
import re
import shutil
import unittest
from pathlib import Path

from helpers import HAVE_FFMPEG, REPO_ROOT, SKIP_FFMPEG_MSG, make_color_video, make_temp_repo, read_json, write_json

import affiliate_plan as ap
import narration as nar
import service
import validate

CREAM = "briefs/sample-cream-handbag/brief.json"
BAG = "briefs/bostanten-wander-bag/brief.json"


class AffiliateCase(unittest.TestCase):
    """Temp repo: real female_02 profile (placeholder image bytes), both product images, prompts."""

    def setUp(self):
        self.root = make_temp_repo()
        shutil.copytree(REPO_ROOT / "prompts", self.root / "prompts")
        real = read_json(REPO_ROOT / "characters/female_02/character.json")
        write_json(self.root / "characters/female_02/character.json", real)
        for paths in real["references"].values():
            for rel in paths:
                (self.root / rel).write_bytes(os.urandom(256))
        for img in ("assets/products/sample-cream-handbag.png", "assets/products/tas-selempang.png"):
            (self.root / img).write_bytes(os.urandom(256))
        (self.root / "assets/reference-videos").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def plan(self, pid="aff-t", brief=CREAM, duration=40.0, **kw):
        return ap.new_plan(pid, "female_02", brief, duration, root=self.root, **kw)

    def run_plan(self, folder):
        ap.run_all(folder, self.root)
        return read_json(folder / "affiliate-plan.json")


class DurationTest(AffiliateCase):
    def test_30_40_50_second_plans(self):
        expected = {30: [8, 8, 8, 6], 40: [8, 8, 8, 8, 8], 50: [8, 8, 8, 8, 8, 5, 5]}
        for seconds, lengths in expected.items():
            with self.subTest(seconds=seconds):
                folder = self.plan(f"aff-d{seconds}", duration=seconds)
                out = self.run_plan(folder)
                p = read_json(folder / "production.json")
                clips = p["clips"]
                self.assertEqual([round(c["end_seconds"] - c["start_seconds"], 2) for c in clips], lengths)
                self.assertEqual(clips[0]["start_seconds"], 0)
                self.assertEqual(clips[-1]["end_seconds"], seconds)
                for a, b in zip(clips, clips[1:]):
                    self.assertEqual(a["end_seconds"], b["start_seconds"])
                self.assertEqual(validate.check_production(folder / "production.json", root=self.root).errors, [])
                self.assertTrue(out["validation"]["valid"], [c for c in out["validation"]["checks"] if c["status"] == "fail"])
                self.assertEqual([c["status"] for c in out["validation"]["checks"] if c["check_id"] == "V02"], ["pass"])
                self.assertEqual(len(out["voiceover"]["segments"]), len(lengths))
                self.assertEqual(len(out["packages"]["seedance"]["clips"]), len(lengths))
                self.assertEqual(len(out["packages"]["google_flow"]["clips"]), len(lengths))
                self.assertEqual(out["validation"]["credit_plan"]["per_provider"]["seedance"]["generations"], len(lengths))

    def test_30_seconds_flags_render_and_trim_for_seedance(self):
        out = self.run_plan(self.plan("aff-d30b", duration=30))
        self.assertEqual(out["validation"]["credit_plan"]["per_provider"]["seedance"]["render_and_trim"], [6.0])
        v04 = next(c for c in out["validation"]["checks"] if c["check_id"] == "V04")
        self.assertEqual(v04["status"], "warn")

    def test_duration_outside_30_to_50_is_refused(self):
        for bad in (25, 55):
            with self.assertRaisesRegex(ap.PlanError, "30–50"):
                self.plan(f"aff-bad{bad}", duration=bad)


class CreamHandbagTest(AffiliateCase):
    def setUp(self):
        super().setUp()
        self.folder = self.plan("aff-cream", brief=CREAM, duration=40)
        self.out = self.run_plan(self.folder)
        self.p = read_json(self.folder / "production.json")

    def test_female_02_and_cream_handbag_consistency(self):
        cream = "assets/products/sample-cream-handbag.png"
        for c in self.out["packages"]["google_flow"]["clips"]:
            self.assertEqual(c["upload_in_order"], [
                "characters/female_02/references/face-full.jpeg", "characters/female_02/references/full-body.jpeg", cream])
            self.assertIn("gold-tone clasp", c["prompt"].lower())
        used = {a["path"] for a in self.p["reference_assets"]}
        self.assertNotIn("characters/female_02/references/reference.jpeg", used, "the cream bag in reference.jpeg is a different bag")
        self.assertNotIn("characters/female_02/references/full-body2.jpg", used)
        self.assertEqual({c["character_id"] for c in (self.out["packages"]["seedance"], self.out["packages"]["google_flow"])}, {"female_02"})
        v03 = next(c for c in self.out["validation"]["checks"] if c["check_id"] == "V03")
        self.assertEqual(v03["status"], "pass", v03["details"])

    def test_three_hooks_and_automatic_selection(self):
        hs = self.out["hook_strategy"]
        self.assertEqual([c["hook_id"] for c in hs["candidates"]], ["H1", "H2", "H3"])
        self.assertEqual(len({c["mechanism"] for c in hs["candidates"]}), 3)
        self.assertEqual(len({c["text"] for c in hs["candidates"]}), 3)
        self.assertIn(hs["selected_hook_id"], ("H1", "H2", "H3"))
        self.assertTrue(self.out["voiceover"]["segments"][0]["text"].startswith(hs["selected_hook"]))
        for c in hs["candidates"]:
            self.assertLessEqual(nar.count_words(c["text"]), ap.HOOK_MAX_WORDS)
        self.assertIn("not a prediction", hs["selection_reason"])

    def test_silent_avatar_and_separate_narration(self):
        segs = [s["text"] for s in self.out["voiceover"]["segments"] if s["text"]]
        texts = [c["prompt"] for c in self.out["packages"]["google_flow"]["clips"]]
        texts += [c["motion_prompt"] for c in self.out["packages"]["seedance"]["clips"]]
        texts += [c["first_frame"]["image_prompt"] for c in self.out["packages"]["seedance"]["clips"]]
        texts += [c["visual_prompt"] + " " + c["avatar_action"] for c in self.out["storyboard"]]
        for t in texts:
            self.assertEqual(nar.speech_leaks(t, segs), [], t[:90])
        for c in self.p["flow_prompts"] + self.p["seedance_prompts"]:
            self.assertIsNone(c["dialogue"])
            self.assertIn("lip-sync", c["avoid"])
        self.assertEqual(self.p["audio_strategy"]["avatar_speaks"], False)
        self.assertIn("cek keranjang kuning", nar.normalize(segs[-1]))
        files = self.out["packages"]["files"]
        self.assertEqual(sorted(files), ["google_flow", "seedance", "voiceover"])
        voice = read_json(self.root / files["voiceover"])
        self.assertEqual(voice["script"], self.p["script"])
        for name in ("seedance", "google_flow"):
            pkg = (self.root / files[name]).read_text(encoding="utf-8")
            for s in segs:
                self.assertNotIn(s, pkg, f"narration leaked into the {name} package")

    def test_seedance_and_flow_json_packages(self):
        sd = read_json(self.root / self.out["packages"]["files"]["seedance"])
        fl = read_json(self.root / self.out["packages"]["files"]["google_flow"])
        for pkg in (sd, fl):
            self.assertIn("not a Seedance or Google Flow upload format", pkg["format_note"])
            self.assertEqual(pkg["duration_seconds"], 40)
        for c in sd["clips"]:
            self.assertEqual(c["generation_mode"], "image_to_video")
            self.assertTrue(c["first_frame"]["save_as"].endswith(f"{c['clip_id']}_first.png"))
            self.assertTrue(c["first_frame"]["requirements"])
            self.assertTrue(c["motion_notes"])
        for c in fl["clips"]:
            self.assertEqual(c["generation_mode"], "ingredients_to_video")
        for c in self.out["storyboard"]:
            for key in ("camera_angle", "framing", "background", "lighting", "avatar_expression", "gestures", "product_interaction", "first_frame"):
                self.assertTrue(c[key], key)
            self.assertTrue(c["motion_notes"])
        self.assertTrue(all(c["continuity"] for c in self.out["storyboard"][1:]))
        self.assertEqual(validate.schema_check(self.out, "affiliate-plan.schema.json", "x", self.root).errors, [])
        ready = self.out["validation"]["readiness"]
        self.assertTrue(ready["google_flow"]["ready"], ready["google_flow"]["blockers"])
        self.assertFalse(ready["seedance"]["ready"], "Seedance first frames still have to be made")

    def test_no_invented_performance_numbers(self):
        text = json.dumps(self.out).lower()
        self.assertIn("does not measure, estimate or invent", text)
        for key in ('"views"', '"engagement_rate"', '"ctr"', '"conversion_rate"', '"likes"'):
            self.assertNotIn(key, text)

    def test_cli_service_runs_one_stage(self):
        old = service.ROOT
        service.ROOT = self.root
        try:
            args = service.build_parser().parse_args(["affiliate-stage", "validate", str(self.folder)])
            out = args.fn(args)
        finally:
            service.ROOT = old
        self.assertEqual(out["result"]["stage"], "validate")
        self.assertTrue(out["result"]["valid"])


class ClaimsAndCreativeTest(AffiliateCase):
    def test_unverified_claims_are_flagged(self):
        folder = self.plan("aff-claims")
        for st in ap.STAGES[:3]:
            ap.run_stage(st, folder, self.root)
        n = len(ap.plan_clips(40, ap.provider_models(self.root, ap.PROVIDERS)))
        segs = ["Lihat tas ini!"] + ["Tas ini anti air dan tahan lama."] + [""] * (n - 3) + ["Diskon hari ini, cek keranjang kuning!"]
        write_json(folder / "creative.json", {"source": "anthropic", "voiceover_segments": segs, "claims_used": ["Anti air"]})
        for st in ("hooks", "adaptation", "voiceover", "storyboard"):
            ap.run_stage(st, folder, self.root)
        with self.assertRaises(ap.PlanError) as cm:
            ap.run_stage("compile", folder, self.root)
        msg = str(cm.exception)
        self.assertIn("not a verified claim", msg)

    def test_camera_moves_and_complex_clips_are_flagged(self):
        folder = self.plan("aff-cam")
        for st in ap.STAGES[:5]:
            ap.run_stage(st, folder, self.root)
        write_json(folder / "creative.json", {"source": "anthropic", "clip_direction": [
            {"camera_direction": "Slow zoom in with an orbit around her",
             "avatar_action": "0–1 s: she lifts the bag. 1–2 s: she turns. 2–3 s: she opens it. 3–4 s: she closes it. 4–8 s: she smiles"}]})
        for st in ("storyboard", "compile", "validate"):
            ap.run_stage(st, folder, self.root)
        v = read_json(folder / "validation.json")
        by = {c["check_id"]: c for c in v["checks"]}
        self.assertEqual(by["V05"]["status"], "warn")
        self.assertIn("zoom", " ".join(by["V05"]["details"]).lower())
        self.assertEqual(by["V06"]["status"], "warn")

    def test_user_hook_library_is_used_when_present(self):
        write_json(self.root / "config/hook-library.json", {"schema_version": "1.0", "hooks": [
            {"hook_id": "my-pov", "language": "id", "mechanism": "curiosity", "template": "POV: nemu {product}", "source": "user notes"}]})
        folder = self.plan("aff-lib")
        out = self.run_plan(folder)
        self.assertTrue(out["sources"]["hook_library"])
        self.assertIn("hook_library:my-pov", [c["source"] for c in out["hook_strategy"]["candidates"]])

    def test_new_plan_guards(self):
        with self.assertRaisesRegex(ap.PlanError, "assets/reference-videos"):
            self.plan("aff-g1", reference="outputs/x.mp4", rights="owned")
        (self.root / "assets/reference-videos/r.mp4").write_bytes(b"x")
        with self.assertRaisesRegex(ap.PlanError, "rights basis"):
            self.plan("aff-g2", reference="assets/reference-videos/r.mp4")
        with self.assertRaisesRegex(ap.PlanError, "not usable"):
            folder = ap.new_plan("aff-g3", "male_09", CREAM, 40, root=self.root)
            ap.run_all(folder, self.root)


@unittest.skipUnless(HAVE_FFMPEG, SKIP_FFMPEG_MSG)
class ReferenceEvidenceTest(AffiliateCase):
    def reference(self, name="ref.mp4", colors=("red", "lime", "blue", "white", "red", "lime")):
        rel = f"assets/reference-videos/{name}"
        make_color_video(self.root / rel, colors=colors, seg_seconds=1.0)
        return rel

    def test_missing_vision_api_uses_labelled_metadata_only_analysis(self):
        folder = self.plan("aff-novision", reference=self.reference(), rights="owned")
        out = self.run_plan(folder)
        src = out["sources"]["reference_analysis"]
        self.assertEqual(src["source"], "mock_metadata_only")
        self.assertIn("no vision provider configured", src["label"])
        ra = out["reference_analysis"]
        self.assertEqual(ra["evidence"], "metadata_only")
        self.assertEqual(ra["hook_mechanisms"], [])
        self.assertTrue(all(c["adapts_reference"] == [] for c in out["hook_strategy"]["candidates"]))
        self.assertIn("not analysed", " ".join(ra["warnings"]))
        self.assertEqual(out["concept"]["borrowed_structure"], [])
        self.assertTrue((folder / "reference/manifest.json").exists())
        self.assertEqual(read_json(folder / "production.json")["mode"], "reference_guided")
        self.assertTrue(out["validation"]["valid"])

    def test_incomplete_reference_evidence_is_labelled(self):
        folder = self.plan("aff-partial", reference=self.reference("ref2.mp4", colors=("red", "blue", "white")), rights="licensed")
        ap.run_stage("preprocess", folder, self.root)
        man = read_json(folder / "reference/manifest.json")
        write_json(folder / "reference/analysis.json", {
            "schema_version": "1.0", "analysis_id": "aff-partial", "source_manifest": "outputs/aff-partial/reference/manifest.json",
            "prompt_version": "reference-analysis@0.1.0", "rights_basis": "licensed",
            "summary": {"duration_seconds": 3, "frames_reviewed": len(man["frames"]), "sampling_interval_seconds": 1, "format": "180x320 (vertical)", "pacing": "fast"},
            "shots": [{"shot_id": "R01", "approx_start_seconds": 0, "approx_end_seconds": 3, "evidence_frames": [1, 2],
                       "observations": [{"aspect": "framing", "statement": "Close-up of a bag held at chest height", "certainty": "observed", "basis": "frames 1-2"},
                                        {"aspect": "product", "statement": "She holds the bag up to the lens", "certainty": "observed", "basis": "frame 1"}]}],
            "global_observations": [], "unknowns": ["Audio"],
            "adaptation_plan": {"character_id": "female_02", "borrow_structure": ["Product-first opening"], "make_original": ["Everything else"],
                                "must_not_copy": ["People, words, music"], "script_fit_notes": ""}})
        write_json(folder / "analysis-source.json", {"source": "manual_import", "label": "Imported analysis (manual Claude)"})
        out = self.run_plan(folder)
        ra = out["reference_analysis"]
        self.assertEqual(ra["evidence"], "incomplete")
        self.assertEqual({m["mechanism"] for m in ra["hook_mechanisms"]}, {"product_first", "close_up_reveal"})
        self.assertIn("No evidence for", " ".join(ra["warnings"]))
        self.assertEqual(ra["sections"]["lighting"]["status"], "unknown")
        self.assertIn("frame(s) were reviewed", " ".join(ra["warnings"]))
        self.assertTrue(any(c["adapts_reference"] for c in out["hook_strategy"]["candidates"]))
        self.assertEqual(out["sources"]["reference_analysis"]["source"], "manual_import")


class RepoFilesTest(unittest.TestCase):
    def test_prompt_and_schemas_exist(self):
        text = (REPO_ROOT / "prompts/affiliate-creative.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"^---\nid: affiliate-creative\nversion: \d+\.\d+\.\d+")
        for s in ("affiliate-plan.schema.json", "hook-library.schema.json"):
            json.loads((REPO_ROOT / "schemas" / s).read_text(encoding="utf-8"))
        self.assertEqual(validate.check_brief(REPO_ROOT / CREAM)[1].errors, [])


if __name__ == "__main__":
    unittest.main()


class N8nWorkflowTest(unittest.TestCase):
    def test_affiliate_workflow_calls_every_stage_through_the_app(self):
        wf = read_json(REPO_ROOT / "n8n/workflows/F-affiliate-studio.json")
        names = [n["name"] for n in wf["nodes"]]
        self.assertEqual(names[0], "Webhook")
        self.assertEqual(names[-1], "Respond")
        urls = [n["parameters"]["url"] for n in wf["nodes"] if n["type"] == "n8n-nodes-base.httpRequest"]
        self.assertEqual([u.rsplit("/", 1)[-1] for u in urls], ["validate"] + list(ap.STAGES))
        self.assertTrue(all("/api/orchestrator/affiliate/" in u and ".plan_id" in u for u in urls))
        for n in wf["nodes"][1:-1]:
            hdrs = {h["name"] for h in n["parameters"]["headerParameters"]["parameters"]}
            self.assertTrue({"x-acs-token", "x-acs-idempotency-key", "x-acs-run-key"} <= hdrs)
        self.assertEqual(wf["settings"]["errorWorkflow"], "acsWfErrors00001")
        self.assertEqual(wf["meta"]["acs_contract"], "acs.affiliate.v1")
        self.assertNotIn("credentials", json.dumps(wf))
