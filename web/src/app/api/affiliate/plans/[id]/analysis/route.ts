import { z } from "zod";
import { route, ok, body, dashboardActor, type Ctx } from "@/server/http";
import { getPlan, importAnalysis, planView, visionPrompt } from "@/server/affiliate";
export const dynamic = "force-dynamic";
/** Manual mode: the reference-analysis prompt and the frames to attach, in order. */
export const GET = route(async (_req: Request, ctx: Ctx<{ id: string }>) => ok(visionPrompt(getPlan((await ctx.params).id))));
/** Manual mode: paste Claude's analysis JSON; the plan is regenerated from it. */
export const POST = route(async (req: Request, ctx: Ctx<{ id: string }>) => {
  const { id } = await ctx.params;
  const { text } = await body(req, z.object({ text: z.string().min(2).max(500_000) }));
  await importAnalysis(id, text, dashboardActor("affiliate-studio"));
  return ok(planView(id));
});
