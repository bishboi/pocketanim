// Every /api call the page makes goes to the engine (Python, 127.0.0.1), which holds the tests' background work.
import { ENGINE } from "@/lib/server";

export const dynamic = "force-dynamic";

async function forward(req: Request, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const url = `${ENGINE}/api/${path.map(encodeURIComponent).join("/")}`;
  const init: RequestInit = { method: req.method, headers: { "Content-Type": "application/json" }, cache: "no-store" };
  if (req.method !== "GET" && req.method !== "HEAD") init.body = await req.text();
  try {
    const r = await fetch(url, init);
    return new Response(await r.text(), { status: r.status, headers: { "Content-Type": "application/json" } });
  } catch {
    return Response.json({ error: "the engine is not running (npm run dev starts it with the app)" }, { status: 502 });
  }
}

export { forward as GET, forward as POST, forward as PUT, forward as DELETE };
