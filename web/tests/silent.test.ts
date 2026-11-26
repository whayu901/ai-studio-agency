/**
 * Silent avatar + voice-over (default mode) in the dashboard pipeline: the mock engine plans the
 * narration per clip and builds clips[]; the Python compiler (tools/service.py silent-compile)
 * turns that into provider prompts. This exercises the TS → Python contract without a Next build.
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { splitClips } from "@/server/pipeline/clips";
import { planNarration, sentences } from "@/server/pipeline/speech";
import { mockCompile, mockScript, mockStoryboard } from "@/server/pipeline/mock";
import { DEFAULT_PERFORMANCE_MODE, silentAudioStrategy } from "@/server/pipeline/motion";
import { buildStagePrompt, parseStageOutput, templatesFor } from "@/server/pipeline/manual";
import { service } from "@/server/python";
import { productionQualityChecks } from "@/server/qc";
import { CampaignInput } from "@/server/schemas";

const repo = path.resolve(__dirname, "../..");
const read = (rel: string) => JSON.parse(fs.readFileSync(path.join(repo, rel), "utf8"));
const BRIEF_REL = "briefs/bostanten-wander-bag-silent-40/brief.json";
let tmp = "";

beforeAll(() => {
  process.env.ACS_REPO_ROOT = repo;
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "acs-silent-"));
  process.env.ACS_DATA_DIR = tmp;
});
afterAll(() => fs.rmSync(tmp, { recursive: true, force: true }));

const brief = read(BRIEF_REL);
const character = read("characters/female_02/character.json");
const flowCfg = read("config/google-flow.json");
const flow = flowCfg.models.find((m: { model_id: string }) => m.model_id === flowCfg.default_model_id);

describe("silent avatar defaults", () => {
  it("is the default performance mode for new campaigns", () => {
    expect(DEFAULT_PERFORMANCE_MODE).toBe("silent_avatar_voiceover");
    const c = CampaignInput.parse({
      name: "T", creation_mode: "original", character_id: "female_02",
      brand: { name: "B", guidelines: [] }, product: { name: "Bag", category: "bag", description: "d", key_features: ["x"], visual_identity: ["grey"] },
      audience: { description: "a", locale: "ID" }, language: "id", objective: "o", cta: "Cek link di bio", duration_seconds: 40, visual_style: "phone",
      script_mode: "ai_generated",
    });
    expect(c.performance_mode).toBe("silent_avatar_voiceover");
  });
  it("uses the silent prompt template and lip-sync is not a QC check", () => {
    expect(templatesFor("prompts", "google_flow", "silent_avatar_voiceover")).toContain("silent-avatar-voiceover");
    expect(templatesFor("prompts", "seedance", "talking_influencer")).toContain("seedance");
    const ids = productionQualityChecks("silent_avatar_voiceover", false).map((q) => q.check_id);
    expect(ids).not.toContain("QC08");
    expect(ids).toContain("QC15");
  });
});

describe("narration planning", () => {
  it("keeps the hook first and the CTA in the last clip, never overfilling a window", () => {
    const clips = splitClips(40, flow);
    const lines = ["Satu tas.", "Kenalin tas ini.", "Satu dua tiga empat lima enam tujuh delapan sembilan sepuluh sebelas dua belas.", "Cek link di bio!"];
    const { segments, dropped } = planNarration(lines, clips, "id");
    expect(segments.length).toBe(5);
    expect(segments[0].sentences[0]).toBe("Satu tas.");
    expect(segments[0].start_seconds).toBe(0.3);
    expect(segments.at(-1)!.sentences.at(-1)).toBe("Cek link di bio!");
    expect(dropped).toEqual([]);
    for (const s of segments) {
      const words = s.sentences.join(" ").split(/\s+/).filter(Boolean).length;
      expect(words / 2).toBeLessThanOrEqual(s.end_seconds - s.start_seconds);
    }
  });
});

describe("mock engine → Python compiler (40 s Female 02 handbag)", () => {
  it("writes narration only, no dialogue in the storyboard, and compiles 5 silent Flow clips", async () => {
    const s = mockScript(brief, "silent_avatar_voiceover", 40, 5);
    expect(sentences(s.script)[0]).toBe("Coba lihat ini.");
    expect(s.script.endsWith("Cek link di bio!")).toBe(true);
    for (const c of s.claims_used) expect(brief.verified_claims.map((v: { claim: string }) => v.claim)).toContain(c);

    const { storyboard } = mockStoryboard(brief, character, "silent_avatar_voiceover", s.script, 40, flow);
    expect(storyboard.every((x) => x.dialogue === null)).toBe(true);

    const production: Record<string, unknown> = {
      schema_version: "1.1", job_id: "silent-web-01", mode: "original", performance_mode: "silent_avatar_voiceover", video_provider: "google_flow",
      audio_strategy: silentAudioStrategy("id"), character_id: "female_02", brief: BRIEF_REL, reference_video_manifest: null,
      duration_seconds: 40, aspect_ratio: "9:16", visual_style: brief.deliverable.visual_style, prompt_versions: {},
      concept: { title: "t", angle: "a", hook: "h", key_message: "k", target_audience: "x", alternatives_considered: [] },
      script: s.script, claims_used: s.claims_used, storyboard, clips: [], character_consistency: [], flow_prompts: [], seedance_prompts: [], continuity: [],
      reference_assets: [], quality_checks: productionQualityChecks("silent_avatar_voiceover", true), status: "DRAFT",
      human_review: { required: true, reviewer: null, approved_on: null, notes: "" },
    };
    const out = mockCompile({ jobId: "silent-web-01", brief, character, production, provider: "google_flow", model: flow, isTest: true, productRights: "owned" });
    expect(out.flow_prompts).toEqual([]);
    expect(out.clips!.length).toBe(5);
    expect(out.clips!.map((c) => c.voiceover.text).join(" ")).toBe(s.script);
    Object.assign(production, { clips: out.clips, audio_strategy: out.audio_strategy, character_consistency: out.character_consistency, reference_assets: out.reference_assets, continuity: out.continuity });

    const rel = path.join(tmp, "outputs/silent-web-01/production.json");
    fs.mkdirSync(path.dirname(rel), { recursive: true });
    fs.writeFileSync(rel, JSON.stringify(production, null, 2));
    const r = await service<{ result: { valid: boolean; errors: string[]; exports: string[] } }>(["silent-compile", rel, "--providers", "google_flow", "--out-dir", path.join(tmp, "outputs/silent-web-01/exports")]);
    expect(r.result.errors).toEqual([]);
    expect(r.result.valid).toBe(true);
    const compiled = JSON.parse(fs.readFileSync(rel, "utf8"));
    expect(compiled.status).toBe("DRAFT");
    expect(compiled.flow_prompts.length).toBe(5);
    for (const c of compiled.flow_prompts) {
      expect(c.dialogue).toBeNull();
      expect(c.prompt).not.toContain("Cek link di bio");
      expect(c.ingredients.filter((p: string) => p.startsWith("characters/")).every((p: string) => p.startsWith("characters/female_02/"))).toBe(true);
    }
    expect(fs.existsSync(path.join(tmp, "outputs/silent-web-01/exports/narration-script.md"))).toBe(true);
  });

  it("manual mode asks Claude for clips[] and accepts them on import", () => {
    const out = parseStageOutput("prompts", {
      character_consistency: ["Same face"], reference_assets: [],
      clips: [{ clip_id: "C01", voiceover: { text: "Halo." } }], audio_strategy: { avatar_speaks: false },
    });
    expect(out.clips.length).toBe(1);
    const ctx = {
      job: { id: "j", character_id: "female_02", creation_mode: "original", performance_mode: "silent_avatar_voiceover", video_provider: "google_flow" },
      brief, character, production: { duration_seconds: 40, performance_mode: "silent_avatar_voiceover", visual_style: "v" },
      configs: { google_flow: flowCfg, seedance: null }, analysis: null, manifest: null,
    } as never;
    const { text } = buildStagePrompt("prompts", ctx);
    expect(text).toContain("silent-avatar-voiceover@0.1.0");
    expect(text).toContain("**never speaks on camera**");
    expect(text).toContain('"clips"');
    expect(text).toContain("Do not write flow_prompts or seedance_prompts");
  });
});
