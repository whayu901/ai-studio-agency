"""Silent avatar + separate voice-over (default mode): compiler, exports and validation rules.

The acceptance case is the 40-second Female 02 handbag ad in
briefs/bostanten-wander-bag-silent-40/: five 8 s clips, one Indonesian narration in five timed
segments, prompts for Google Flow and Seedance exported separately from the narration.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import unittest
from pathlib import Path

from helpers import REPO_ROOT, make_temp_repo, read_json, write_json

import narration as nar
import new_production
import service
import silent_avatar
import validate

FIXTURE = "briefs/bostanten-wander-bag-silent-40/expected-production.json"
JOB = "bostanten-silent-40-01"

DIALOGUE_PATTERNS = [
    r"\bsays?\b", r"\bspeaks\b", r"\btalks?\b", r"\btalking\b", r"\blip[\s-]?sync", r"\bdialogue\b",
    r"\bnarrat", r"\bvoice[\s-]?over\b", r"[\"“”]",
]


class SilentRepoCase(unittest.TestCase):
    """Temp repo with female_02 active (real profile, placeholder image bytes) and the bag image."""

    def setUp(self):
        self.root = make_temp_repo()
        real = read_json(REPO_ROOT / "characters/female_02/character.json")
        write_json(self.root / "characters/female_02/character.json", real)
        for paths in real["references"].values():
            for rel in paths:
                (self.root / rel).write_bytes(os.urandom(256))
        (self.root / "assets/products/tas-selempang.png").write_bytes(os.urandom(256))
        self.prod_path = self.root / "outputs" / JOB / "production.json"
        self.prod = read_json(REPO_ROOT / FIXTURE)
        write_json(self.prod_path, self.prod)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def check(self, prod, ready=False):
        write_json(self.prod_path, prod)
        return validate.check_production(self.prod_path, check_ready=ready, root=self.root)

    def compiled(self):
        r = silent_avatar.run(self.prod_path, root=self.root)
        self.assertTrue(r["valid"], r["errors"])
        return r, read_json(self.prod_path)


class AcceptanceTest(SilentRepoCase):
    """The 40 s Female 02 handbag ad, end to end, with no human step in between."""

    def setUp(self):
        super().setUp()
        self.result, self.p = self.compiled()
        self.exports = self.prod_path.parent / "exports"

    def test_five_coordinated_8_second_clips_for_both_providers(self):
        p = self.p
        self.assertEqual(p["duration_seconds"], 40)
        self.assertEqual(p["character_id"], "female_02")
        for key in ("clips", "flow_prompts", "seedance_prompts"):
            with self.subTest(key=key):
                self.assertEqual([c["clip_id"] for c in p[key]], ["C01", "C02", "C03", "C04", "C05"])
                self.assertEqual([(c["start_seconds"], c["end_seconds"]) for c in p[key]], [(0, 8), (8, 16), (16, 24), (24, 32), (32, 40)])

    def test_json_contract(self):
        p = self.p
        self.assertEqual(p["schema_version"], "1.1")
        self.assertEqual(p["performance_mode"], "silent_avatar_voiceover")
        a = p["audio_strategy"]
        self.assertEqual((a["avatar_speaks"], a["lip_sync_required"], a["voiceover_mode"], a["generation_audio"]),
                         (False, False, "external_postproduction", "none"))
        for c in p["clips"]:
            for field in ("visual_prompt", "avatar_expression", "avatar_action", "camera_direction"):
                self.assertTrue(c[field].strip(), f"{c['clip_id']}.{field}")
            self.assertEqual(set(c["voiceover"]) >= {"text", "start_seconds", "end_seconds", "delivery_style"}, True)

    def test_one_indonesian_script_and_five_timed_segments(self):
        p = self.p
        segs = [c["voiceover"] for c in p["clips"]]
        self.assertEqual(len(segs), 5)
        self.assertTrue(all(s["text"].strip() for s in segs))
        self.assertEqual(p["script"], " ".join(s["text"] for s in segs))
        for c in p["clips"]:
            vo = c["voiceover"]
            self.assertGreaterEqual(vo["start_seconds"], c["start_seconds"])
            self.assertLessEqual(vo["end_seconds"], c["end_seconds"])
            self.assertLessEqual(vo["estimated_seconds"], vo["end_seconds"] - vo["start_seconds"])
        self.assertTrue(segs[0]["text"].startswith("Satu tas, tiga cara pakai."), "affiliate hook first")
        self.assertIn("cek link di bio", nar.normalize(segs[-1]["text"]), "affiliate CTA last")
        hook = nar.sentences(segs[0]["text"])[0]
        self.assertLessEqual(segs[0]["start_seconds"] + nar.estimate_seconds(hook, "id"), 3.0)

    def test_no_dialogue_or_lip_sync_in_any_visual_prompt(self):
        p = self.p
        lines = [c["voiceover"]["text"] for c in p["clips"]]
        prompts = [c["prompt"] for c in p["flow_prompts"] + p["seedance_prompts"]]
        prompts += [c["visual_prompt"] + " " + c["avatar_action"] + " " + c["avatar_expression"] for c in p["clips"]]
        prompts += [i["prompt"] for i in self.result["image_prompts"]]
        for text in prompts:
            self.assertEqual(nar.speech_leaks(text, lines), [], text[:80])
            low = text.lower()
            for sent in nar.sentences(" ".join(lines)):
                self.assertNotIn(nar.normalize(sent), nar.normalize(low))
            # Speech words may appear only negated ("she does not speak"); never as a request.
            for clause in re.split(r"[.;,]", low):
                if re.search(r"\b(not|no|never)\b", clause):
                    continue
                for pat in DIALOGUE_PATTERNS:
                    self.assertIsNone(re.search(pat, clause), f"{pat!r} in {clause!r}")
        for c in p["flow_prompts"] + p["seedance_prompts"]:
            self.assertIsNone(c["dialogue"])
            self.assertIn("lip-sync", c["avoid"])
        self.assertTrue(all(s["dialogue"] is None for s in p["storyboard"]))

    def test_character_and_handbag_consistency(self):
        p = self.p
        profile = read_json(self.root / "characters/female_02/character.json")
        for c in p["flow_prompts"]:
            self.assertEqual(c["ingredients"], [
                "characters/female_02/references/face-full.jpeg",
                "characters/female_02/references/full-body.jpeg",
                "assets/products/tas-selempang.png",
            ])
            self.assertIn(profile["physical_description"], c["prompt"])
            self.assertIn("Mauve-taupe sports crop top", c["prompt"])
            self.assertIn("one-piece rounded top handle", c["prompt"])
        refs = [a["path"] for a in p["reference_assets"] if a["kind"] == "character_reference"]
        self.assertTrue(all(r.startswith("characters/female_02/") for r in refs))
        self.assertNotIn("characters/female_02/references/reference.jpeg", refs, "cream-bag reference must not be used")
        self.assertNotIn("characters/female_02/references/full-body2.jpg", refs, "alternate outfit must not be used")
        for sp in p["seedance_prompts"]:
            self.assertIn("keep that face, hair, outfit and product unchanged", sp["prompt"])
        self.assertEqual(len(p["continuity"]), 4)

    def test_validated_automatically_and_ready_without_approval(self):
        self.assertTrue(self.result["ready"], self.result["ready_errors"])
        self.assertEqual(self.p["status"], "READY_FOR_MANUAL_RENDER")
        self.assertIsNone(self.p["human_review"]["reviewer"])
        self.assertEqual(validate.check_production(self.prod_path, check_ready=True, root=self.root).errors, [])

    def test_exports_are_separate_files(self):
        names = sorted(Path(x).name for x in self.result["exports"])
        self.assertEqual(names, ["google-flow-prompts.md", "narration-script.md", "narration.json", "narration.srt",
                                 "seedance-first-frames.json", "seedance-prompts.md"])
        narration = self.p["script"]
        for name in ("google-flow-prompts.md", "seedance-prompts.md", "seedance-first-frames.json"):
            text = (self.exports / name).read_text(encoding="utf-8")
            for seg in self.p["clips"]:
                self.assertNotIn(seg["voiceover"]["text"], text, f"narration leaked into {name}")
        md = (self.exports / "narration-script.md").read_text(encoding="utf-8")
        self.assertIn(narration, md)
        self.assertIn("00:00:32.300", md)
        data = read_json(self.exports / "narration.json")
        self.assertEqual(len(data["segments"]), 5)
        self.assertEqual(data["language"], "id")
        srt = (self.exports / "narration.srt").read_text(encoding="utf-8")
        self.assertIn("00:00:00,300 --> 00:00:07,600", srt)
        self.assertEqual(srt.count(" --> "), 5)

    def test_recompile_is_stable(self):
        before = self.prod_path.read_text(encoding="utf-8")
        r = silent_avatar.run(self.prod_path, root=self.root)
        self.assertTrue(r["valid"])
        self.assertEqual(self.prod_path.read_text(encoding="utf-8"), before)


class ValidationRulesTest(SilentRepoCase):
    def setUp(self):
        super().setUp()
        _, self.good = self.compiled()

    def mutate(self, fn, ready=False):
        p = copy.deepcopy(self.good)
        fn(p)
        rep = self.check(p, ready)
        return "\n".join(rep.errors), "\n".join(rep.warnings)

    def test_narration_text_in_visual_prompt_is_rejected(self):
        line = self.good["clips"][1]["voiceover"]["text"]
        err, _ = self.mutate(lambda p: p["clips"][1].__setitem__("visual_prompt", p["clips"][1]["visual_prompt"] + " " + line))
        self.assertIn("contains narration text", err)
        err, _ = self.mutate(lambda p: p["flow_prompts"][1].__setitem__("prompt", p["flow_prompts"][1]["prompt"] + " " + line))
        self.assertIn("flow clip C02 prompt contains narration text", err)

    def test_speech_requests_are_rejected_but_negations_allowed(self):
        err, _ = self.mutate(lambda p: p["clips"][0].__setitem__("avatar_action", "She says hello to the camera"))
        self.assertIn("asks for speech", err)
        err, _ = self.mutate(lambda p: p["seedance_prompts"][0].__setitem__("prompt", p["seedance_prompts"][0]["prompt"] + ' She smiles and adds: "ini keren banget kan".'))
        self.assertIn("quoted line", err)
        err, _ = self.mutate(lambda p: p["flow_prompts"][2].__setitem__("prompt", p["flow_prompts"][2]["prompt"] + " Upbeat background music plays."))
        self.assertIn("asks for music", err)
        err, _ = self.mutate(lambda p: p["clips"][0].__setitem__("camera_direction", "Static framing; she does not speak and her lips stay closed"))
        self.assertEqual(err, "")

    def test_dialogue_fields_must_stay_empty(self):
        err, _ = self.mutate(lambda p: p["flow_prompts"][0].__setitem__("dialogue", "Satu tas, tiga cara pakai."))
        self.assertIn("flow clip C01 has dialogue", err)
        err, _ = self.mutate(lambda p: p["storyboard"][0].__setitem__("dialogue", "Halo"))
        self.assertIn("narration lives in clips[].voiceover", err)

    def test_audio_strategy_and_schema_version(self):
        err, _ = self.mutate(lambda p: p["audio_strategy"].__setitem__("avatar_speaks", True))
        self.assertIn("avatar_speaks must be false", err)
        err, _ = self.mutate(lambda p: p["audio_strategy"].__setitem__("lip_sync_required", True))
        self.assertIn("lip_sync_required must be false", err)
        err, _ = self.mutate(lambda p: p.__setitem__("schema_version", "1.0"))
        self.assertIn("needs schema_version '1.1'", err)
        err, _ = self.mutate(lambda p: p.pop("audio_strategy"))
        self.assertIn("audio_strategy is missing", err)
        _, warn = self.mutate(lambda p: p["audio_strategy"].__setitem__("generation_audio", "ambient"))
        self.assertIn("explicitly configured", warn)

    def test_timeline_and_segment_windows(self):
        err, _ = self.mutate(lambda p: p["clips"][2]["voiceover"].__setitem__("end_seconds", 25))
        self.assertIn("falls outside its clip", err)
        err, _ = self.mutate(lambda p: p["clips"][3].__setitem__("start_seconds", 25))
        self.assertIn("timeline clip C04: gap", err)
        long = " ".join(["kata"] * 30)
        err, _ = self.mutate(lambda p: p["clips"][3]["voiceover"].__setitem__("text", long))
        self.assertIn("narration needs about 15s", err)

    def test_provider_prompts_must_match_the_timeline(self):
        err, _ = self.mutate(lambda p: p["flow_prompts"].pop())
        self.assertIn("missing timeline clip(s) C05", err)

    def test_hook_and_cta_are_required_for_render(self):
        def late_hook(p):
            p["clips"][0]["voiceover"]["text"] = "Ini BOSTANTEN Wander Bag, bahannya kulit PU dan tingginya pas sekali."
            p["script"] = " ".join(c["voiceover"]["text"] for c in p["clips"])
        err, warn = self.mutate(late_hook)
        self.assertNotIn("hook", err)
        self.assertIn("first 3 s", warn)
        err, _ = self.mutate(late_hook, ready=True)
        self.assertIn("must land within the first 3 s", err)

        def no_cta(p):
            p["clips"][4]["voiceover"]["text"] = "Beratnya nol koma dua tiga kilo."
            p["script"] = " ".join(c["voiceover"]["text"] for c in p["clips"])
        err, _ = self.mutate(no_cta, ready=True)
        self.assertIn("does not contain the brief's CTA", err)

    def test_script_must_equal_narration(self):
        err, _ = self.mutate(lambda p: p.__setitem__("script", "Teks lain."))
        self.assertIn("script must be the voice-over segments joined", err)

    def test_invented_discount_scarcity_testimonial_rejected(self):
        def add(text):
            def fn(p):
                p["clips"][4]["voiceover"]["text"] = text + " Cek link di bio, ya!"
                p["script"] = " ".join(c["voiceover"]["text"] for c in p["clips"])
            return fn
        for text, label in (("Lagi diskon!", "discount"), ("Stok terbatas.", "scarcity"), ("Udah aku pakai sebulan.", "testimonial")):
            with self.subTest(label=label):
                err, _ = self.mutate(add(text))
                self.assertIn(label, err)

    def test_duration_outside_30_to_50_warns(self):
        def shorten(p):
            p["duration_seconds"] = 24
            p["clips"] = p["clips"][:3]
            p["flow_prompts"] = p["flow_prompts"][:3]
            p["seedance_prompts"] = p["seedance_prompts"][:3]
            p["storyboard"] = p["storyboard"][:3]
            p["continuity"] = p["continuity"][:2]
            p["script"] = " ".join(c["voiceover"]["text"] for c in p["clips"])
        _, warn = self.mutate(shorten)
        self.assertIn("planned for 30–50 s ads", warn)


class CompilerTest(SilentRepoCase):
    def test_invalid_timeline_never_overwrites_the_plan(self):
        p = copy.deepcopy(self.prod)
        p["clips"][0]["visual_prompt"] += " She talks to the camera."
        write_json(self.prod_path, p)
        before = self.prod_path.read_text(encoding="utf-8")
        r = silent_avatar.run(self.prod_path, root=self.root)
        self.assertFalse(r["valid"])
        self.assertEqual(self.prod_path.read_text(encoding="utf-8"), before)
        self.assertFalse((self.prod_path.parent / "exports").exists())

    def test_refuses_other_modes_and_empty_timeline(self):
        p = copy.deepcopy(self.prod)
        p["performance_mode"] = "talking_influencer"
        write_json(self.prod_path, p)
        with self.assertRaisesRegex(silent_avatar.CompileError, "this compiler is for silent_avatar_voiceover"):
            silent_avatar.run(self.prod_path, root=self.root)
        p["performance_mode"] = "silent_avatar_voiceover"
        p["clips"] = []
        write_json(self.prod_path, p)
        with self.assertRaisesRegex(silent_avatar.CompileError, "clips\\[\\] is empty"):
            silent_avatar.run(self.prod_path, root=self.root)

    def test_single_provider_and_no_status_change(self):
        r = silent_avatar.run(self.prod_path, providers=["seedance"], set_status=False, root=self.root)
        self.assertTrue(r["valid"], r["errors"])
        p = read_json(self.prod_path)
        self.assertEqual(p["status"], "DRAFT")
        self.assertEqual(p["flow_prompts"], [])
        self.assertEqual(len(p["seedance_prompts"]), 5)
        frames = [a for a in p["reference_assets"] if a["kind"] == "start_frame"]
        self.assertEqual(len(frames), 5)

    def test_missing_seedance_frames_do_not_block_a_flow_render(self):
        _, p = self.compiled()
        rep = validate.check_production(self.prod_path, check_ready=True, root=self.root)
        self.assertEqual(rep.errors, [])
        self.assertIn("only needed to render with the other provider", "\n".join(rep.warnings))
        p["video_provider"] = "seedance"
        rep = self.check(p, ready=True)
        self.assertIn("frames/C01_first.png is missing on disk", "\n".join(rep.errors))


class NarrationHelpersTest(unittest.TestCase):
    def test_estimates_and_timecodes(self):
        self.assertEqual(nar.estimate_seconds("satu dua tiga empat", "id"), 2.0)
        self.assertEqual(nar.timecode(32.3), "00:00:32.300")
        self.assertEqual(nar.sentences("Satu tas, tiga cara. Cek link di bio, ya!"), ["Satu tas, tiga cara.", "Cek link di bio, ya!"])

    def test_risky_phrases_allowed_when_a_claim_backs_them(self):
        self.assertEqual(nar.risky_phrases("Bahannya kulit PU.", ["Bahan kulit PU"]), [])
        self.assertTrue(nar.risky_phrases("Ini tas terbaik!", ["Bahan kulit PU"]))
        self.assertEqual(nar.risky_phrases("Tahan air!", ["Tahan air sampai 1 jam"]), [])


class ScaffoldAndServiceTest(SilentRepoCase):
    def test_new_production_defaults_to_silent_mode(self):
        path = new_production.scaffold("silent-01", Path("briefs/bostanten-wander-bag-silent-40/brief.json"), None, root=self.root)
        p = read_json(path)
        self.assertEqual(p["performance_mode"], "silent_avatar_voiceover")
        self.assertEqual(p["schema_version"], "1.1")
        self.assertEqual(p["clips"], [])
        self.assertFalse(p["audio_strategy"]["avatar_speaks"])
        qc8 = next(q for q in p["quality_checks"] if q["check_id"] == "QC08")
        self.assertNotIn("lip", qc8["dimension"].lower())
        self.assertEqual(validate.check_production(path, root=self.root).errors, [])
        path = new_production.scaffold("talk-01", Path("briefs/demo-001/brief.json"), "female_02", root=self.root,
                                       performance_mode="talking_influencer")
        self.assertEqual(read_json(path)["schema_version"], "1.0")

    def test_service_silent_compile_keeps_status(self):
        old_root = service.ROOT
        service.ROOT = self.root
        try:
            args = service.build_parser().parse_args(["silent-compile", str(self.prod_path), "--providers", "google_flow",
                                                      "--out-dir", str(self.prod_path.parent / "exports")])
            out = args.fn(args)
        finally:
            service.ROOT = old_root
        self.assertTrue(out["result"]["valid"], out["result"]["errors"])
        self.assertEqual(read_json(self.prod_path)["status"], "DRAFT")
        self.assertIn(f"outputs/{JOB}/exports/narration-script.md", out["result"]["exports"])


class RepoFixtureTest(unittest.TestCase):
    def test_committed_fixture_is_valid(self):
        rep = validate.check_production(REPO_ROOT / FIXTURE)
        self.assertEqual(rep.errors, [])
        brief = read_json(REPO_ROOT / "briefs/bostanten-wander-bag-silent-40/brief.json")
        self.assertEqual(brief["deliverable"]["performance_mode"], "silent_avatar_voiceover")
        self.assertEqual(brief["deliverable"]["duration_seconds"], 40)


if __name__ == "__main__":
    unittest.main()
