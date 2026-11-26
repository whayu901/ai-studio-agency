/**
 * AI Affiliate Studio backend, end to end in a sandbox (temp copy of schemas/config/tools/prompts/
 * characters/briefs + its own SQLite): create a plan → generate (direct orchestration) → every
 * stage runs through tools/service.py. No API key is set, so the "missing vision API" path is used.
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { AffiliateInput, createPlan, engineFor, generate, getPlan, listProducts, planView } from "@/server/affiliate";
import { resetDbForTests } from "@/server/db";
import { buildContent, estimateCostUsd } from "@/server/providers/ai";

const repo = path.resolve(__dirname, "../..");
let sb = "";
const actor = { type: "human" as const, name: "test", source: "dashboard" as const };
const hasFfmpeg = (() => { try { execFileSync("ffmpeg", ["-version"], { stdio: "ignore" }); return true; } catch { return false; } })();

beforeAll(() => {
  sb = fs.mkdtempSync(path.join(os.tmpdir(), "acs-aff-"));
  for (const d of ["schemas", "config", "tools", "prompts", "briefs"]) fs.cpSync(path.join(repo, d), path.join(sb, d), { recursive: true, filter: (s) => !s.includes("__pycache__") });
  fs.mkdirSync(path.join(sb, "characters"), { recursive: true });
  fs.copyFileSync(path.join(repo, "characters/registry.json"), path.join(sb, "characters/registry.json"));
  for (const id of ["female_01", "female_02"]) {
    const prof = JSON.parse(fs.readFileSync(path.join(repo, `characters/${id}/character.json`), "utf8"));
    fs.mkdirSync(path.join(sb, `characters/${id}/references`), { recursive: true });
    fs.writeFileSync(path.join(sb, `characters/${id}/character.json`), JSON.stringify(prof));
    for (const rel of Object.values(prof.references).flat() as string[]) fs.writeFileSync(path.join(sb, rel), Buffer.from(`placeholder ${rel}`));
  }
  fs.mkdirSync(path.join(sb, "assets/products"), { recursive: true });
  fs.mkdirSync(path.join(sb, "assets/reference-videos"), { recursive: true });
  fs.mkdirSync(path.join(sb, "outputs"), { recursive: true });
  for (const img of ["sample-cream-handbag.png", "tas-selempang.png"]) fs.writeFileSync(path.join(sb, "assets/products", img), Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0]));
  process.env.ACS_REPO_ROOT = sb;
  process.env.ACS_DATA_DIR = path.join(sb, "data");
  delete process.env.ANTHROPIC_API_KEY;
  process.env.ACS_ORCHESTRATOR = "direct";
  resetDbForTests();
});
afterAll(() => {
  resetDbForTests();
  fs.rmSync(sb, { recursive: true, force: true });
});

const base = { character_id: "female_02", duration_seconds: 40, product: { kind: "brief", brief: "briefs/sample-cream-handbag/brief.json", image_rights: "owned" } };

describe("affiliate input", () => {
  it("accepts only 30–50 s and needs a declared rights basis for a reference", () => {
    expect(AffiliateInput.safeParse({ ...base, duration_seconds: 25 }).success).toBe(false);
    expect(AffiliateInput.safeParse({ ...base, duration_seconds: 55 }).success).toBe(false);
    expect(AffiliateInput.safeParse({ ...base, reference: { path: "assets/reference-videos/a.mp4" } }).success).toBe(false);
    expect(AffiliateInput.safeParse({ ...base, reference: { path: "https://tiktok.com/x.mp4", rights: "owned" } }).success).toBe(false);
    const ok = AffiliateInput.parse(base);
    expect(ok.providers).toEqual(["seedance", "google_flow"]);
    expect(ok.ai_mode).toBe("auto");
  });
  it("without an API key, auto falls back to the labelled template / metadata-only path", () => {
    const e = engineFor("auto");
    expect(e.engine).toBe("mock");
    expect(e.reason).toContain("ANTHROPIC_API_KEY");
    expect(engineFor("anthropic").engine).toBe("mock");
  });
  it("vision requests attach frames as image blocks and count them in the cost estimate", () => {
    const content = buildContent("analyse", [{ media_type: "image/jpeg", data: "AAAA", label: "Frame 1 at 0s" }]) as any[];
    expect(content.map((b) => b.type)).toEqual(["text", "image", "text"]);
    expect(content[1].source).toEqual({ type: "base64", media_type: "image/jpeg", data: "AAAA" });
    expect(estimateCostUsd("claude-sonnet-5-5", 100, 1000, 10)).toBeGreaterThan(estimateCostUsd("claude-sonnet-5-5", 100, 1000, 0));
  });
});

describe("affiliate plan vertical slice (direct orchestration)", () => {
  it("lists briefs as products, sample ones labelled", () => {
    const products = listProducts();
    expect(products.find((p) => p.brief === "briefs/sample-cream-handbag/brief.json")?.is_sample).toBe(true);
  });

  it("Female 02 + cream handbag, 40 s: hooks, narration, storyboard and both provider packages", async () => {
    const plan = await createPlan(AffiliateInput.parse({ ...base, reference: null }), actor);
    const r = await generate(plan.id, actor);
    expect(r.mode).toBe("direct");
    const v = planView(plan.id);
    expect(v.plan.status).toBe("done");
    const out = v.result!;
    expect(out.hook_strategy.candidates).toHaveLength(3);
    expect(out.voiceover.segments).toHaveLength(5);
    expect(out.storyboard).toHaveLength(5);
    expect(out.packages.seedance.clips).toHaveLength(5);
    expect(out.packages.google_flow.clips).toHaveLength(5);
    expect(out.validation.valid).toBe(true);
    const narration = out.voiceover.segments.map((s: any) => s.text).filter(Boolean);
    for (const c of out.packages.google_flow.clips) {
      for (const line of narration) expect(c.prompt).not.toContain(line);
      expect(c.upload_in_order).not.toContain("characters/female_02/references/reference.jpeg");
      expect(c.upload_in_order).toContain("assets/products/sample-cream-handbag.png");
    }
    expect(out.sources.creative).toBe("template");
    expect(out.reference_analysis.evidence).toBe("none");
    expect(Object.keys(getPlan(plan.id).stages)).toHaveLength(9);
    expect(fs.existsSync(path.join(sb, out.packages.files.voiceover))).toBe(true);
  });

  it("a missing avatar stops the plan; no other avatar is substituted", async () => {
    await expect(createPlan(AffiliateInput.parse({ ...base, character_id: "male_09" }), actor)).rejects.toThrow(/no other avatar is substituted/);
  });

  it.skipIf(!hasFfmpeg)("reference video without a vision API: labelled metadata-only analysis, plan still generated", async () => {
    const rel = "assets/reference-videos/aff-ref.mp4";
    execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=180x320:r=25:d=4", "-c:v", "mpeg4", "-pix_fmt", "yuv420p", path.join(sb, rel)]);
    const plan = await createPlan(AffiliateInput.parse({ ...base, duration_seconds: 30, reference: { path: rel, rights: "owned" } }), actor);
    await generate(plan.id, actor);
    const out = planView(plan.id).result!;
    expect(out.sources.reference_analysis.source).toBe("mock_metadata_only");
    expect(out.reference_analysis.evidence).toBe("metadata_only");
    expect(out.reference_analysis.warnings.join(" ")).toContain("not analysed");
    expect(out.storyboard).toHaveLength(4);
    expect(JSON.parse(fs.readFileSync(path.join(sb, `outputs/${plan.id}/request.json`), "utf8")).vision_unavailable_reason).toContain("ANTHROPIC_API_KEY");
  });

  it("50 s plan with a new product whose features are not verified claims", async () => {
    const plan = await createPlan(AffiliateInput.parse({
      ...base, duration_seconds: 50,
      product: { kind: "new", name: "Botol Minum Uji", category: "Bottle", description: "Test bottle", key_features: ["Tutup ulir", "Tahan panas 12 jam"],
                 visual_identity: ["Silinder hijau"], verified_claims: [{ claim: "Kapasitas 500 ml", source: "test listing" }], image: "assets/products/tas-selempang.png", image_rights: "owned" },
    }), actor);
    await generate(plan.id, actor);
    const out = planView(plan.id).result!;
    expect(out.storyboard).toHaveLength(7);
    expect(out.voiceover.script).not.toContain("12 jam");
    expect(out.voiceover.claims_used).toEqual(["Kapasitas 500 ml"]);
  });
});
