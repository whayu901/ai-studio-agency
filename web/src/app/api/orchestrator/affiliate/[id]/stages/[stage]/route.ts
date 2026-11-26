import { route, ok, type Ctx } from "@/server/http";
import { callbackActor } from "../../../../_shared";
import { idempotent } from "@/server/orchestrator";
import { AFFILIATE_STAGES, runAffiliateStage, type AffiliateStage } from "@/server/affiliate";
import { badRequest } from "@/server/errors";
export const dynamic = "force-dynamic";
/** One Affiliate Studio stage, run by n8n (workflow F). Same functions as the dashboard's direct mode. */
export const POST = route(async (req: Request, ctx: Ctx<{ id: string; stage: string }>) => {
  const { actor, key } = callbackActor(req);
  const { id, stage } = await ctx.params;
  if (!AFFILIATE_STAGES.includes(stage as AffiliateStage)) throw badRequest(`unknown stage ${stage}`);
  return ok(await idempotent(key, id, `affiliate:${stage}`, () => runAffiliateStage(id, stage as AffiliateStage, actor)));
});
