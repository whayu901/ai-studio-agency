import { route, ok, body, dashboardActor } from "@/server/http";
import { AffiliateInput, createPlan, generate, listPlans, planView } from "@/server/affiliate";
import { AppError } from "@/server/errors";
export const dynamic = "force-dynamic";
export const GET = route(async () => ok({ plans: listPlans() }));
/** Create a plan and generate it right away (no intermediate approval: everything is validated automatically). */
export const POST = route(async (req: Request) => {
  const input = await body(req, AffiliateInput);
  const actor = dashboardActor("affiliate-studio");
  const plan = await createPlan(input, actor);
  try {
    await generate(plan.id, actor);
  } catch (e) {
    // The plan and its error stay visible; the page shows which stage failed.
    if (!(e instanceof AppError)) throw e;
    return ok({ ...planView(plan.id), generate_error: { code: e.code, message: e.message } }, 201);
  }
  return ok(planView(plan.id), 201);
});
