import { route, ok } from "@/server/http";
import { uploadAsset } from "@/server/affiliate";
import { badRequest } from "@/server/errors";
export const dynamic = "force-dynamic";
/** Raw body; ?kind=video|image&filename=. Reference videos only from the user's own, authorized files. */
export const POST = route(async (req: Request) => {
  const url = new URL(req.url);
  const kind = url.searchParams.get("kind");
  if (kind !== "video" && kind !== "image") throw badRequest("kind must be video or image");
  return ok(await uploadAsset(kind, req.body, url.searchParams.get("filename") ?? ""), 201);
});
