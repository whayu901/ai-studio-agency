import { z } from "zod";
import { route, ok, body, type Ctx } from "@/server/http";
import { callbackActor } from "../../../_shared";
import { AFFILIATE_CONTRACT, getPlan } from "@/server/affiliate";
import { badRequest } from "@/server/errors";
export const dynamic = "force-dynamic";
/** n8n's first step: check the acs.affiliate.v1 payload against the plan the app holds. */
export const POST = route(async (req: Request, ctx: Ctx<{ id: string }>) => {
  callbackActor(req);
  const { id } = await ctx.params;
  const p = await body(req, z.object({ contract: z.literal(AFFILIATE_CONTRACT), plan_id: z.string(), character_id: z.string(), duration_seconds: z.number() }).passthrough());
  const plan = getPlan(id);
  const errors: string[] = [];
  if (p.plan_id !== id) errors.push("plan_id mismatch");
  if (p.character_id !== plan.character_id) errors.push("character_id mismatch");
  if (p.duration_seconds !== plan.duration_seconds) errors.push("duration mismatch");
  if (errors.length) throw badRequest(`payload does not match the plan: ${errors.join(", ")}`);
  return ok({ valid: true, plan_id: id, state: plan.status, label: "payload matches the plan" });
});
