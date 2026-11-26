import { redirect } from "next/navigation";

/** The AI Affiliate Studio is the primary experience. The previous dashboard lives at /advanced. */
export default function Home() {
  redirect("/studio/affiliate");
}
