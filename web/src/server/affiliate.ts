/**
 * AI Affiliate Studio (V7): reference video + product + avatar + duration → a silent-avatar ad
 * plan. The business rules live in tools/affiliate_plan.py; this module keeps the plan's state in
 * SQLite, runs the stages (in-process or through n8n), and calls Claude only when the user has
 * configured an API key and budget. Nothing here renders video or calls a paid video API.
 */
import fs from "node:fs";
import path from "node:path";
import { z } from "zod";
import { db, now, parseJson } from "./db";
import { env } from "./env";
import { AppError, badRequest, conflict, notFound, unprocessable } from "./errors";
import { readJsonFile, repoPath, safeFileName, saveUpload, writeJsonFile } from "./files";
import { log, redact } from "./log";
import { loadCharacters, type Json } from "./pipeline/context";
import { extractJson } from "./pipeline/manual";
import { aiStatus, runAnthropic, type PromptImage } from "./providers/ai";
import { service } from "./python";
import { ID_RE, CHARACTER_RE } from "./schemas";
import type { Actor } from "./states";

export const AFFILIATE_STAGES = ["preprocess", "vision", "hooks", "adaptation", "voiceover", "storyboard", "compile", "validate", "results"] as const;
export type AffiliateStage = (typeof AFFILIATE_STAGES)[number];
export const STAGE_LABELS: Record<AffiliateStage, string> = {
  preprocess: "Reference preprocessing", vision: "AI vision analysis", hooks: "Hook selection", adaptation: "Creative adaptation",
  voiceover: "Voice-over script", storyboard: "Storyboard", compile: "Provider prompt compilation", validate: "JSON validation", results: "Results",
};
export const AFFILIATE_CONTRACT = "acs.affiliate.v1";
const MAX_VISION_FRAMES = 20;

const text = (max = 500) => z.string().trim().min(1).max(max);
const Rights = z.enum(["owned", "licensed", "written_permission", "internal_test_only"]);

export const AffiliateInput = z.object({
  character_id: z.string().regex(CHARACTER_RE, "choose an avatar"),
  duration_seconds: z.number().min(30, "30–50 seconds").max(50, "30–50 seconds"),
  providers: z.array(z.enum(["seedance", "google_flow"])).min(1).default(["seedance", "google_flow"]),
  ai_mode: z.enum(["auto", "mock", "manual", "anthropic"]).default("auto"),
  reference: z.object({
    path: z.string().regex(/^assets\/reference-videos\/[^/]+\.(mp4|mov)$/i, "upload the reference video first"),
    rights: Rights,
    rights_note: z.string().trim().max(300).default(""),
  }).nullable().default(null),
  product: z.discriminatedUnion("kind", [
    z.object({
      kind: z.literal("brief"),
      brief: z.string().regex(/^briefs\/[a-z0-9][a-z0-9-]*\/brief\.json$/, "pick a product"),
      /** Declared by the user for the product photo; sample briefs are always internal_test_only. */
      image_rights: Rights,
    }),
    z.object({
      kind: z.literal("new"),
      name: text(200), category: text(120), description: text(1000),
      key_features: z.array(text()).min(1).max(20), visual_identity: z.array(text()).min(1).max(20),
      verified_claims: z.array(z.object({ claim: text(), source: text() })).max(30).default([]),
      prohibited_claims: z.array(text()).max(30).default([]),
      cta: text(120).default("Cek keranjang kuning"),
      image: z.string().regex(/^assets\/products\/[^\0]+\.(jpg|jpeg|png|webp)$/i, "upload a product image"),
      image_rights: Rights.default("owned"),
      language: z.string().regex(/^[a-z]{2}$/).default("id"),
    }),
  ]),
});
export type AffiliateInput = z.infer<typeof AffiliateInput>;

export interface AffiliatePlanRow {
  id: string;
  status: "created" | "running" | "done" | "failed";
  current_stage: string | null;
  ai_mode: string;
  character_id: string;
  duration_seconds: number;
  folder: string;
  input: AffiliateInput;
  stages: Record<string, Json>;
  error: string | null;
  attempts: number;
  created_at: string;
  updated_at: string;
}

const toRow = (r: Record<string, unknown>): AffiliatePlanRow => ({ ...(r as unknown as AffiliatePlanRow), input: parseJson(r.input, {} as AffiliateInput), stages: parseJson(r.stages, {}) });

export function getPlan(id: string): AffiliatePlanRow {
  if (!ID_RE.test(id)) throw badRequest("invalid plan id");
  const r = db().prepare("SELECT * FROM affiliate_plans WHERE id=?").get(id) as Record<string, unknown> | undefined;
  if (!r) throw notFound(`plan ${id} not found`);
  return toRow(r);
}

export function listPlans(limit = 30): AffiliatePlanRow[] {
  return (db().prepare("SELECT * FROM affiliate_plans ORDER BY created_at DESC LIMIT ?").all(limit) as Record<string, unknown>[]).map(toRow);
}

function update(id: string, f: Partial<Pick<AffiliatePlanRow, "status" | "current_stage" | "error" | "attempts">> & { stages?: Record<string, Json> }) {
  const sets: string[] = [];
  const vals: (string | number | null)[] = [];
  for (const [k, v] of Object.entries(f)) {
    sets.push(`${k}=?`);
    vals.push(k === "stages" ? JSON.stringify(v) : (v as string | number | null));
  }
  db().prepare(`UPDATE affiliate_plans SET ${sets.join(", ")}, updated_at=? WHERE id=?`).run(...vals, now(), id);
}

/** The effective creative/vision engine: "auto" uses the API only when it is configured. */
export function engineFor(mode: string): { engine: "anthropic" | "mock" | "manual"; reason: string | null } {
  const a = aiStatus().modes.anthropic;
  if (mode === "anthropic" || mode === "auto") {
    if (a.available) return { engine: "anthropic", reason: null };
    return { engine: mode === "auto" ? "mock" : "mock", reason: a.reason ?? "Anthropic API not available" };
  }
  return { engine: mode as "mock" | "manual", reason: null };
}

/** Products the user can pick: every brief in briefs/ (sample briefs are labelled). */
export function listProducts(): Json[] {
  const dir = repoPath("briefs/.keep").replace(/\.keep$/, "");
  if (!fs.existsSync(dir)) return [];
  const out: Json[] = [];
  for (const d of fs.readdirSync(dir, { withFileTypes: true })) {
    const rel = `briefs/${d.name}/brief.json`;
    if (!d.isDirectory() || !fs.existsSync(path.join(dir, d.name, "brief.json"))) continue;
    try {
      const b = readJsonFile<Json>(path.join(dir, d.name, "brief.json"));
      out.push({
        brief: rel, name: b.product?.name, category: b.product?.category, image: b.product_images?.[0] ?? null,
        image_exists: !!b.product_images?.[0] && fs.existsSync(repoPath(b.product_images[0])),
        is_sample: !!b.is_sample, verified_claims: (b.verified_claims ?? []).length, language: b.script?.language ?? "id", cta: b.campaign?.cta,
      });
    } catch {
      /* skip unreadable briefs */
    }
  }
  return out.sort((a, b) => Number(a.is_sample) - Number(b.is_sample) || String(a.name).localeCompare(String(b.name)));
}

/** Upload a reference video (authorized by the user) or a product image. Nothing is downloaded. */
export async function uploadAsset(kind: "video" | "image", body: ReadableStream<Uint8Array> | null, filename: string) {
  const name = safeFileName(filename, kind);
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
  const rel = kind === "video" ? `assets/reference-videos/aff-${stamp}-${name}` : `assets/products/affiliate/${stamp}-${name}`;
  if (fs.existsSync(repoPath(rel))) throw conflict(`${rel} already exists; rename the file`);
  const r = await saveUpload(body, repoPath(rel), kind);
  return { path: rel, ...r };
}

function newBrief(planId: string, p: Extract<AffiliateInput["product"], { kind: "new" }>): Json {
  return {
    schema_version: "1.0", brief_id: planId, is_sample: false,
    brand: { name: p.name.split(/\s+[—–-]\s+/)[0], guidelines: ["Only claims from verified_claims; everything else is [CLAIM NEEDED]"] },
    product: { name: p.name, category: p.category, description: p.description, key_features: p.key_features, visual_identity: p.visual_identity, price: null, where_to_buy: "Affiliate link" },
    product_images: [p.image], verified_claims: p.verified_claims, prohibited_claims: p.prohibited_claims,
    target_audience: { description: "Affiliate shoppers on TikTok Shop and Shopee", age_range: null, locale: "ID", language: p.language },
    campaign: { objective: "Click-through to the affiliate link", concept_direction: null, tone: ["casual", "honest"], cta: p.cta, platforms: ["TikTok Shop", "Shopee"] },
    deliverable: { duration_seconds: 40, aspect_ratio: "9:16", visual_style: "Natural smartphone video, daylight, realistic, lightly handheld", performance_mode: "silent_avatar_voiceover" },
    script: { mode: "ai_generated", custom_script: null, language: p.language },
  };
}

export async function createPlan(input: AffiliateInput, actor: Actor): Promise<AffiliatePlanRow> {
  const { characters } = await loadCharacters();
  // Never substitute another avatar.
  if (!characters[input.character_id]) throw unprocessable(`avatar ${input.character_id} is not usable (missing or invalid profile); no other avatar is substituted`);
  if (input.reference && !fs.existsSync(repoPath(input.reference.path))) throw unprocessable(`reference video ${input.reference.path} is missing`);
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 12);
  const id = `aff-${stamp}-${Math.random().toString(36).slice(2, 6)}`;
  const folder = `outputs/${id}`;
  let briefRel: string;
  let imageRights = "owned";
  if (input.product.kind === "brief") {
    if (!fs.existsSync(repoPath(input.product.brief))) throw notFound(`${input.product.brief} not found`);
    briefRel = input.product.brief;
    imageRights = input.product.image_rights;
  } else {
    if (!fs.existsSync(repoPath(input.product.image))) throw unprocessable(`product image ${input.product.image} is missing`);
    briefRel = `${folder}/brief.json`;
    writeJsonFile(repoPath(briefRel), newBrief(id, input.product));
    const rep = await service<{ report: { valid: boolean; errors: string[] } }>(["brief", briefRel]);
    if (!rep.report.valid) {
      fs.rmSync(repoPath(folder), { recursive: true, force: true });
      throw new AppError(422, "brief_invalid", `the product details are not valid: ${rep.report.errors.join("; ")}`);
    }
    imageRights = input.product.image_rights;
  }
  const args = ["affiliate-new", "--plan", id, "--character", input.character_id, "--brief", briefRel, "--duration", String(input.duration_seconds),
    "--providers", input.providers.join(","), "--product-image-rights", imageRights, "--ai-mode", input.ai_mode];
  if (input.reference) args.push("--reference", input.reference.path, "--rights", input.reference.rights, "--rights-note", input.reference.rights_note);
  await service(args);
  db().prepare(`INSERT INTO affiliate_plans (id, status, current_stage, ai_mode, character_id, duration_seconds, folder, input, stages, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)`).run(id, "created", null, input.ai_mode, input.character_id, input.duration_seconds, folder, JSON.stringify(input), "{}", now(), now());
  log("info", "affiliate plan created", { plan: id, by: actor.name ?? actor.type });
  return getPlan(id);
}

// ----------------------------------------------------------------------------- AI (only when configured)

function patchRequest(plan: AffiliatePlanRow, patch: Json) {
  const rel = `${plan.folder}/request.json`;
  writeJsonFile(repoPath(rel), { ...readJsonFile<Json>(repoPath(rel)), ...patch });
}

function framesFor(plan: AffiliatePlanRow): { manifest: Json; images: PromptImage[] } {
  const manifest = readJsonFile<Json>(repoPath(`${plan.folder}/reference/manifest.json`));
  const frames: Json[] = manifest.frames ?? [];
  const step = Math.max(1, Math.ceil(frames.length / MAX_VISION_FRAMES));
  const picked = frames.filter((_, i) => i % step === 0).slice(0, MAX_VISION_FRAMES);
  const images = picked.map((f) => {
    const ext = path.extname(f.path).toLowerCase();
    return {
      media_type: (ext === ".png" ? "image/png" : ext === ".webp" ? "image/webp" : "image/jpeg") as PromptImage["media_type"],
      data: fs.readFileSync(repoPath(`${plan.folder}/reference/${f.path}`)).toString("base64"),
      label: `Frame ${f.index} at ${f.timestamp_seconds}s`,
    };
  });
  return { manifest, images };
}

/** Fill prompts/reference-analysis.md for this plan (used by the API call and by manual export). */
export function visionPrompt(plan: AffiliatePlanRow): { text: string; frames: string[] } {
  const tpl = fs.readFileSync(path.join(env().repoRoot, "prompts", "reference-analysis.md"), "utf8");
  const noFront = tpl.replace(/^---\n[\s\S]*?\n---\n/, "");
  const idx = noFront.search(/\n---\n/);
  const bodyText = (idx >= 0 ? noFront.slice(idx + 5) : noFront).trim();
  const manifest = readJsonFile<Json>(repoPath(`${plan.folder}/reference/manifest.json`));
  const values: Record<string, string> = {
    MANIFEST: JSON.stringify(manifest, null, 2), CHARACTER_ID: plan.character_id, CUSTOM_SCRIPT: "none", ANALYSIS_ID: plan.id,
  };
  const filled = bodyText.replace(/\{\{([A-Z_]+)\}\}/g, (m, k: string) => values[k] ?? m);
  const footer = "\n\nReturn ONE JSON object that follows schemas/reference-analysis.schema.json, in one ```json block. " +
    "Describe hook mechanisms, scene structure, camera angle, framing, background, lighting, motion, product interaction, pacing and CTA patterns " +
    "only as far as the frames show them; mark everything else unknown. Never estimate views, engagement or sales.";
  return { text: filled + footer, frames: (manifest.frames ?? []).map((f: Json) => `${plan.folder}/reference/${f.path}`) };
}

async function visionWithClaude(plan: AffiliatePlanRow) {
  const { images } = framesFor(plan);
  const { text } = visionPrompt(plan);
  const reply = await runAnthropic(text, plan.id, "affiliate_vision", images);
  const analysis = extractJson(reply);
  const rel = `${plan.folder}/reference/analysis.json`;
  writeJsonFile(repoPath(rel), analysis);
  const r = await service<{ report: { valid: boolean; errors: string[] } }>(["analysis", rel]);
  if (!r.report.valid) {
    fs.rmSync(repoPath(rel), { force: true });
    throw new AppError(422, "analysis_invalid", `the vision analysis did not validate: ${r.report.errors.slice(0, 5).join("; ")}`);
  }
  writeJsonFile(repoPath(`${plan.folder}/analysis-source.json`), { source: "anthropic_vision", label: `Claude vision (${env().anthropic.model}) on ${images.length} frame(s)` });
}

async function creativeWithClaude(plan: AffiliatePlanRow) {
  const { text } = await service<{ text: string }>(["affiliate-creative-prompt", plan.folder]);
  const reply = await runAnthropic(text, plan.id, "affiliate_creative");
  writeJsonFile(repoPath(`${plan.folder}/creative.json`), { ...extractJson(reply), source: "anthropic" });
}

// ----------------------------------------------------------------------------- stages

export async function runAffiliateStage(id: string, stage: AffiliateStage, actor: Actor): Promise<Json> {
  if (!AFFILIATE_STAGES.includes(stage)) throw badRequest(`unknown stage ${stage}`);
  const plan = getPlan(id);
  const { engine, reason } = engineFor(plan.ai_mode);
  update(id, { status: "running", current_stage: stage, error: null });
  try {
    if (stage === "vision" && plan.input.reference) {
      const analysisRel = `${plan.folder}/reference/analysis.json`;
      if (!fs.existsSync(repoPath(analysisRel))) {
        if (engine === "anthropic") await visionWithClaude(plan);
        else patchRequest(plan, { vision_unavailable_reason: engine === "manual" ? "manual mode: import a Claude analysis to replace the metadata-only one" : reason });
      }
    }
    if (stage === "hooks" && engine === "anthropic" && !fs.existsSync(repoPath(`${plan.folder}/creative.json`))) await creativeWithClaude(plan);
    const r = await service<{ result: Json }>(["affiliate-stage", stage, plan.folder], 300_000);
    const stages = { ...getPlan(id).stages, [stage]: { ...r.result, label: STAGE_LABELS[stage], at: now(), by: actor.name ?? actor.type, source: actor.source } };
    const last = stage === AFFILIATE_STAGES[AFFILIATE_STAGES.length - 1];
    update(id, { stages, status: last ? "done" : "running", current_stage: stage });
    return { stage, label: STAGE_LABELS[stage], ...r.result };
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    update(id, { status: "failed", error: redact(`${STAGE_LABELS[stage]}: ${msg}`).slice(0, 1000) });
    throw e;
  }
}

/** Run every stage in order, in-process ("direct"). */
export async function runAllStages(id: string, actor: Actor): Promise<Json[]> {
  const out: Json[] = [];
  for (const st of AFFILIATE_STAGES) out.push(await runAffiliateStage(id, st, actor));
  return out;
}

/** Generate: direct mode runs the stages here; n8n mode hands the chain to the acs-affiliate-studio workflow. */
export async function generate(id: string, actor: Actor): Promise<{ mode: "direct" | "n8n"; results?: Json[]; response?: unknown }> {
  const plan = getPlan(id);
  if (plan.status === "running") throw conflict("this plan is already being generated");
  update(id, { attempts: plan.attempts + 1, status: "running", error: null });
  const e = env();
  if (e.orchestrator !== "n8n") return { mode: "direct", results: await runAllStages(id, { ...actor, source: "direct" }) };
  if (e.orchestratorToken.length < 16) throw new AppError(503, "not_configured", "ACS_ORCHESTRATOR_TOKEN is not set; run scripts/setup-local-env.sh");
  const payload = {
    contract: AFFILIATE_CONTRACT, event: "affiliate.submitted", idempotency_key: `${id}:affiliate:v${plan.attempts + 1}`,
    plan_id: id, character_id: plan.character_id, duration_seconds: plan.duration_seconds, providers: plan.input.providers,
    ai_mode: plan.ai_mode, has_reference: !!plan.input.reference, requested_at: now(),
  };
  db().prepare("INSERT OR IGNORE INTO orchestration_runs (job_id, workflow, idempotency_key, status, request, created_at, updated_at) VALUES (?,?,?,?,?,?,?)")
    .run(null, "acs-affiliate-studio", payload.idempotency_key, "submitted", JSON.stringify(payload), now(), now());
  try {
    const resp = await fetch(`${e.n8nUrl}/webhook/acs-affiliate-studio`, {
      method: "POST", headers: { "content-type": "application/json", "x-acs-token": e.orchestratorToken }, body: JSON.stringify(payload), signal: AbortSignal.timeout(600_000),
    });
    const body = parseJson<Json>(await resp.text(), {});
    const status = resp.ok && getPlan(id).status === "done" ? "completed" : "failed";
    db().prepare("UPDATE orchestration_runs SET status=?, response=?, execution_id=COALESCE(execution_id, ?), updated_at=? WHERE idempotency_key=?")
      .run(status, JSON.stringify(body), typeof body.execution_id === "string" ? body.execution_id : null, now(), payload.idempotency_key);
    if (!resp.ok) throw new AppError(502, "n8n_error", `n8n answered ${resp.status}${resp.status === 404 ? " — is the ACS F · Affiliate Studio workflow imported and active?" : ""}`);
    if (getPlan(id).status !== "done") update(id, { status: "failed", error: getPlan(id).error ?? "the n8n workflow ended before the results stage" });
    return { mode: "n8n", response: body };
  } catch (err) {
    if (err instanceof AppError) throw err;
    update(id, { status: "failed", error: `could not reach n8n at ${e.n8nUrl}` });
    throw new AppError(502, "n8n_unreachable", `could not reach n8n at ${e.n8nUrl}. Start it with: docker compose -f n8n/docker-compose.yml up -d`);
  }
}

/** Manual mode: paste Claude's reference analysis; the plan is regenerated from the hooks on. */
export async function importAnalysis(id: string, pasted: string, actor: Actor) {
  const plan = getPlan(id);
  if (!plan.input.reference) throw conflict("this plan has no reference video");
  if (!fs.existsSync(repoPath(`${plan.folder}/reference/manifest.json`))) throw conflict("run Generate first so the frames are extracted");
  const analysis = extractJson(pasted);
  const rel = `${plan.folder}/reference/analysis.json`;
  const backup = fs.existsSync(repoPath(rel)) ? fs.readFileSync(repoPath(rel), "utf8") : null;
  writeJsonFile(repoPath(rel), analysis);
  const r = await service<{ report: { valid: boolean; errors: string[] } }>(["analysis", rel]);
  if (!r.report.valid) {
    if (backup !== null) fs.writeFileSync(repoPath(rel), backup);
    else fs.rmSync(repoPath(rel), { force: true });
    throw new AppError(422, "analysis_invalid", `the analysis did not validate: ${r.report.errors.slice(0, 5).join("; ")}`, r.report);
  }
  writeJsonFile(repoPath(`${plan.folder}/analysis-source.json`), { source: "manual_import", label: "Imported analysis (manual Claude with the extracted frames)" });
  const out: Json[] = [];
  for (const st of AFFILIATE_STAGES.slice(AFFILIATE_STAGES.indexOf("vision"))) out.push(await runAffiliateStage(id, st, actor));
  return out;
}

export function planView(id: string) {
  const plan = getPlan(id);
  const exportRel = `${plan.folder}/affiliate-plan.json`;
  const result = fs.existsSync(repoPath(exportRel)) ? readJsonFile<Json>(repoPath(exportRel)) : null;
  return { plan, export_path: result ? exportRel : null, result, engine: engineFor(plan.ai_mode), stage_labels: STAGE_LABELS, stages: AFFILIATE_STAGES };
}
