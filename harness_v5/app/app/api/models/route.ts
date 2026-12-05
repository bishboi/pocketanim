// OpenRouter's models with their prices (its public list, no key): for the model picker and the cost estimate.
export const revalidate = 3600;

type Model = { id: string; name?: string; context_length?: number; pricing?: { prompt?: string; completion?: string } };

export async function GET() {
  try {
    const r = await fetch("https://openrouter.ai/api/v1/models", { next: { revalidate: 3600 } });
    const d = (await r.json()) as { data: Model[] };
    const out = d.data
      .filter((m) => !m.id.includes(":") && Number(m.pricing?.completion ?? 0) > 0)
      .map((m) => ({ id: m.id, name: m.name ?? m.id, context: m.context_length ?? 0,
                     in: Number(m.pricing?.prompt ?? 0) * 1e6, out: Number(m.pricing?.completion ?? 0) * 1e6 }))
      .sort((a, b) => a.id.localeCompare(b.id));
    return Response.json(out);
  } catch {
    return Response.json([]);
  }
}
