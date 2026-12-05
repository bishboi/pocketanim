// The page's calls to its own /api routes (which go on to the engine).
export async function api<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const r = await fetch(`/api/${path}`, {
    method: init?.method ?? "GET",
    headers: { "Content-Type": "application/json" },
    body: init?.body === undefined ? undefined : JSON.stringify(init.body),
    cache: "no-store",
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((d as { error?: string }).error || `${r.status}`);
  return d as T;
}

export const usd = (v?: number | null) => (v == null ? "–" : v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(3)}`);
export const secs = (v?: number | null) => (v == null ? "–" : v < 60 ? `${v.toFixed(0)} s` : `${Math.floor(v / 60)} min ${Math.round(v % 60)} s`);
export const ago = (t: number) => new Date(t * 1000).toLocaleString();
