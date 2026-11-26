import { route, ok, type Ctx } from "@/server/http";
import { planView } from "@/server/affiliate";
export const dynamic = "force-dynamic";
export const GET = route(async (_req: Request, ctx: Ctx<{ id: string }>) => ok(planView((await ctx.params).id)));
