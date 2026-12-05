// Every /api call the page makes goes to the engine (Python, 127.0.0.1), which holds the tests' background work.
import { ENGINE } from "@/lib/server";

export const dynamic = "force-dynamic";

async function forward(req: Request, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const url = `${ENGINE}/api/${path.map(encodeURIComponent).join("/")}${new URL(req.url).search}`;
  const type = req.headers.get("content-type") || "application/json";
  const init: RequestInit = { method: req.method, headers: { "Content-Type": type }, cache: "no-store" };
  // (bytes as they came: a PDF upload is the body itself)
  if (req.method !== "GET" && req.method !== "HEAD") init.body = Buffer.from(await req.arrayBuffer());
  try {
    const r = await fetch(url, init);
    return new Response(await r.text(), { status: r.status, headers: { "Content-Type": "application/json" } });
  } catch {
    return Response.json({ error: "the engine is not running (npm run dev starts it with the app)" }, { status: 502 });
  }
}

export { forward as GET, forward as POST, forward as PUT, forward as DELETE };
