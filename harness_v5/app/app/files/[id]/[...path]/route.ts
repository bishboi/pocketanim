// A test's files, straight from disk: the voice, each job's video (in byte ranges, so it seeks), frames, code, the
// model's answer and the render's log. `?download=1` sends the video as a file to keep.
import { createReadStream, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { Readable } from "node:stream";
import { RUNS } from "@/lib/server";

export const dynamic = "force-dynamic";

const TYPES: Record<string, string> = { mp4: "video/mp4", wav: "audio/wav", jpg: "image/jpeg", py: "text/plain; charset=utf-8",
                                        md: "text/plain; charset=utf-8", log: "text/plain; charset=utf-8", txt: "text/plain; charset=utf-8" };
const ALLOWED = /^(voice\.wav|narration\.txt|j\d+\/(video\.mp4|frames\.jpg|scene\.py|answer\.md|render\.log|attempts\/\d+-(p\d+-)?(answer\.md|scene\.py)|parts\/\d+\/(scene\.py|answer\.md|render\.log|part\.mp4)))$/;

export async function GET(req: Request, ctx: { params: Promise<{ id: string; path: string[] }> }) {
  const { id, path } = await ctx.params;
  const rel = path.join("/");
  if (!/^[\w-]+$/.test(id) || !ALLOWED.test(rel)) return new Response("not served", { status: 404 });
  const file = resolve(join(RUNS, id, rel));
  if (!file.startsWith(RUNS)) return new Response("not served", { status: 404 });
  let size: number;
  try {
    size = statSync(file).size;
  } catch {
    return new Response("not found", { status: 404 });
  }
  const type = TYPES[rel.split(".").pop() ?? ""] ?? "application/octet-stream";
  const headers: Record<string, string> = { "Content-Type": type, "Accept-Ranges": "bytes", "Cache-Control": "no-store" };
  if (new URL(req.url).searchParams.get("download")) headers["Content-Disposition"] = `attachment; filename="${id}-${rel.split("/")[0]}.mp4"`;
  const m = /bytes=(\d+)-(\d*)/.exec(req.headers.get("range") ?? "");
  const start = m ? Number(m[1]) : 0;
  const end = m && m[2] ? Math.min(Number(m[2]), size - 1) : size - 1;
  if (start >= size) return new Response(null, { status: 416, headers: { "Content-Range": `bytes */${size}` } });
  headers["Content-Length"] = String(end - start + 1);
  if (m) headers["Content-Range"] = `bytes ${start}-${end}/${size}`;
  const body = Readable.toWeb(createReadStream(file, { start, end })) as ReadableStream;
  return new Response(body, { status: m ? 206 : 200, headers });
}
