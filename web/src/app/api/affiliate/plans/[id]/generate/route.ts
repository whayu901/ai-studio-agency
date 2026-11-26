import { route, ok, dashboardActor, type Ctx } from "@/server/http";
import { generate, planView } from "@/server/affiliate";
export const dynamic = "force-dynamic";
/** Re-run every stage (e.g. after changing the Hook Library or configuring the API). */
export const POST = route(async (_req: Request, ctx: Ctx<{ id: string }>) => {
  const { id } = await ctx.params;
  const r = await generate(id, dashboardActor("affiliate-studio"));
  return ok({ ...planView(id), mode: r.mode });
});
