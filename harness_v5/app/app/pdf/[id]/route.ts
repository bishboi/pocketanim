// A book's PDF, as uploaded (opened in the browser's own viewer).
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { BOOKS } from "@/lib/server";

export const dynamic = "force-dynamic";

export async function GET(_req: Request, ctx: { params: Promise<{ id: string }> }) {
  const { id } = await ctx.params;
  if (!/^[\w-]+$/.test(id)) return new Response("not served", { status: 404 });
  try {
    const data = await readFile(join(BOOKS, id, "source.pdf"));
    return new Response(new Uint8Array(data), { headers: { "Content-Type": "application/pdf", "Cache-Control": "no-store" } });
  } catch {
    return new Response("not found", { status: 404 });
  }
}
