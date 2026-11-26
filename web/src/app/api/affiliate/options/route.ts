import fs from "node:fs";
import { route, ok } from "@/server/http";
import { listProducts } from "@/server/affiliate";
import { repoPath } from "@/server/files";
import { loadCharacters, loadConfigs } from "@/server/pipeline/context";
import { aiStatus } from "@/server/providers/ai";
export const dynamic = "force-dynamic";
/** Everything the Affiliate Studio form needs: avatars, products, providers and which AI paths are available. */
export const GET = route(async () => {
  const [{ characters }, configs] = await Promise.all([loadCharacters(), loadConfigs()]);
  const avatars = Object.values(characters).map((c: any) => ({
    character_id: c.character_id, display_name: c.display_name, status: c.status,
    image: c.references?.close_up?.[0] ?? c.references?.front?.[0] ?? null,
  }));
  const model = (cfg: any) => cfg && (cfg.models.find((m: any) => m.model_id === cfg.default_model_id) ?? cfg.models[0]);
  const flow = model(configs.google_flow);
  const sd = model(configs.seedance);
  return ok({
    avatars, products: listProducts(), ai: aiStatus(),
    providers: {
      seedance: sd && { label: sd.label, max_clip_seconds: sd.max_clip_seconds, clip_durations: sd.clip_durations, verified: sd.verified },
      google_flow: flow && { label: flow.label, max_clip_seconds: flow.max_clip_seconds, verified: flow.verified },
    },
    hook_library: fs.existsSync(repoPath("config/hook-library.json")),
  });
});
