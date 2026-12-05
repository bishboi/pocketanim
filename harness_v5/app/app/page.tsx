"use client";

import { useEffect, useMemo, useState } from "react";
import { api, ago, usd } from "@/lib/api";
import { AutoFix, PartSelect } from "@/lib/ui";
import type { BookRow, Config, ModelInfo, Summary, TestRow } from "@/lib/types";

const SAMPLE = `How can a pot of boiling water move a train?
Start with a kettle. When water boils, it turns into steam, and steam takes up far more space than the water did.
Trap that steam in a closed boiler, and it pushes hard on every wall.
Now give it one wall that can move: a piston inside a cylinder.
The steam pushes the piston forward.
A valve then lets the steam in on the other side, and the piston is pushed back.
Burn coal, boil water, push a piston, turn a wheel.`;

// A rough cost for one video: the prompt and narration in, about 9,000 tokens of code out.
function estimate(m: ModelInfo | undefined, promptChars: number, narrationChars: number) {
  if (!m) return null;
  const tin = (promptChars + narrationChars * 1.4) / 3.6;
  return (tin * m.in + 9000 * m.out) / 1e6;
}

export default function Home() {
  const [config, setConfig] = useState<Config | null>(null);
  const [tests, setTests] = useState<TestRow[]>([]);
  const [books, setBooks] = useState<BookRow[]>([]);
  const [uploading, setUploading] = useState(false);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [summary, setSummary] = useState<Summary[]>([]);
  const [tab, setTab] = useState<"new" | "board">("new");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  // the form
  const [title, setTitle] = useState("");
  const [narration, setNarration] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [extra, setExtra] = useState("");
  const [voice, setVoice] = useState("");
  const [quality, setQuality] = useState("m");
  const [partSeconds, setPartSeconds] = useState(180);
  const [autoFix, setAutoFix] = useState(true);
  const [prompt, setPrompt] = useState("");
  const [showPrompt, setShowPrompt] = useState(false);

  useEffect(() => {
    api<Config>("config").then((c) => { setConfig(c); setPicked(c.models); setVoice(c.voices.at(-1) || ""); setPrompt(c.prompt); })
      .catch((e) => setErr(e.message));
    fetch("/api/models").then((r) => r.json()).then(setModels).catch(() => {});
    api<Summary[]>("summary").then(setSummary).catch(() => {});
  }, []);

  useEffect(() => {
    let stop = false;
    const load = () => {
      api<TestRow[]>("tests").then((t) => { if (!stop) setTests(t); }).catch(() => {});
      api<BookRow[]>("books").then((b) => { if (!stop) setBooks(b); }).catch(() => {});
    };
    load();
    const id = setInterval(load, 4000);
    return () => { stop = true; clearInterval(id); };
  }, []);

  const byId = useMemo(() => Object.fromEntries(models.map((m) => [m.id, m])), [models]);
  const total = picked.reduce((s, m) => s + (estimate(byId[m], prompt.length, narration.length) ?? 0), 0);

  const toggle = (m: string) => setPicked((p) => (p.includes(m) ? p.filter((x) => x !== m) : [...p, m]));
  const addExtra = () => {
    const m = extra.trim();
    if (m && !picked.includes(m)) setPicked([...picked, m]);
    setExtra("");
  };

  async function upload(f: File | undefined) {
    if (!f) return;
    setErr("");
    setUploading(true);
    try {
      const r = await fetch(`/api/books?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "Content-Type": "application/pdf" }, body: f });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || `${r.status}`);
      window.location.href = `/b/${d.id}`;
    } catch (e) {
      setErr((e as Error).message);
      setUploading(false);
    }
  }

  async function start() {
    setErr("");
    setBusy(true);
    try {
      const t = await api<{ id: string }>("tests", {
        method: "POST",
        body: { title, narration, models: picked, voice, quality, part_seconds: partSeconds, auto_fix: autoFix, prompt: prompt === config?.prompt ? "" : prompt },
      });
      window.location.href = `/t/${t.id}`;
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  }

  const choices = Array.from(new Set([...(config?.models ?? []), ...picked]));

  return (
    <>
      <div className="top">
        <h1>harness v5</h1>
        <span className="sub">free-form Manim, written whole in one call, rendered as written, compared across models</span>
      </div>
      <div className="wrap">
        {config && !config.key && (
          <div className="banner">No <code>OPENROUTER_API_KEY</code>: put it in <code>harness_v5/.env.local</code> (or harness_v3&apos;s), then restart <code>npm run dev</code>.</div>
        )}
        {config && !config.python_ok && (
          <div className="banner">No Python with Manim at <code>{config.python}</code>: run <code>harness_v3/setup.sh</code> once, or set <code>V5_PYTHON</code>.</div>
        )}
        {err && <div className="banner">{err}</div>}
        <div className="grid2">
          <div>
          <div className="card list">
            <h2>From a PDF</h2>
            <p className="soft small" style={{ marginTop: 0 }}>Upload a book or chapter: Datalab reads it, a model writes the transcript of a few
              short videos from the pages you pick, and each becomes a test.</p>
            {config && !config.datalab && <p className="small" style={{ color: "var(--warn)" }}>No <code>DATALAB_API_KEY</code> (harness_v5/.env.local): the PDF is read by Datalab.</p>}
            <label className="upload">
              <input type="file" accept="application/pdf,.pdf" disabled={uploading} onChange={(e) => upload(e.target.files?.[0])} />
              {uploading ? "Uploading…" : "Upload a PDF"}
            </label>
            {books.map((b) => (
              <a key={b.id} className="item" href={`/b/${b.id}`}>
                <div>{b.title}</div>
                <div className="row small soft" style={{ marginTop: 3 }}>
                  <span className={`chip ${b.status === "reading" ? "running" : b.status}`}>{b.status}</span>
                  <span>{b.pages} pages</span>
                  <span>{b.videos} videos, {b.built} built</span>
                  <span className="money">{usd(b.cost)}</span>
                </div>
              </a>
            ))}
          </div>
          <div className="card list">
            <h2>Tests</h2>
            {tests.length === 0 && <p className="soft small">No test yet.</p>}
            {tests.map((t) => (
              <a key={t.id} className="item" href={`/t/${t.id}`}>
                <div>{t.title}</div>
                <div className="row small soft" style={{ marginTop: 3 }}>
                  <span className={`chip ${t.status}`}>{t.status}</span>
                  <span className="money">{usd(t.cost)}</span>
                  <span>{t.rendered}/{t.models} rendered</span>
                  <span>{ago(t.created)}</span>
                </div>
              </a>
            ))}
          </div>
          </div>

          <div>
            <div className="tabs">
              <button className={tab === "new" ? "on" : ""} onClick={() => setTab("new")}>New test</button>
              <button className={tab === "board" ? "on" : ""} onClick={() => setTab("board")}>Models compared</button>
            </div>
            {tab === "new" ? (
              <div className="card">
                <p className="soft small" style={{ marginTop: 0 }}>
                  The narration is spoken once (each line timed), then every model picked writes the whole video in ONE call. Each
                  is rendered exactly as written: nothing is mended unless you press <b>Fix once</b> or edit the code by hand, and
                  both are counted apart from the first try.
                </p>
                <label>Title (optional)</label>
                <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="How a steam engine moves a train" />
                <label>Narration: one spoken sentence a line</label>
                <textarea rows={9} value={narration} onChange={(e) => setNarration(e.target.value)} placeholder={SAMPLE} />
                <div className="row" style={{ marginTop: 4 }}>
                  <button onClick={() => setNarration(SAMPLE)}>Use the sample</button>
                  <span className="soft small">{narration.split(/\s+/).filter(Boolean).length} words ≈ {Math.round(narration.split(/\s+/).filter(Boolean).length / 2.4)} s</span>
                </div>

                <label>Models (each writes its own video)</label>
                <div className="picked">
                  {choices.map((m) => {
                    const e = estimate(byId[m], prompt.length, narration.length);
                    return (
                      <span key={m} className={`chip ${picked.includes(m) ? "on" : ""}`} onClick={() => toggle(m)} title={byId[m] ? `$${byId[m].in}/M in, $${byId[m].out}/M out` : ""}>
                        {m}{e != null ? ` · ~${usd(e)}` : ""}
                      </span>
                    );
                  })}
                </div>
                <div className="row" style={{ marginTop: 6, flexWrap: "nowrap" }}>
                  <input list="models" value={extra} onChange={(e) => setExtra(e.target.value)} onKeyDown={(e) => e.key === "Enter" && addExtra()}
                         placeholder="add any OpenRouter model: provider/model" />
                  <button onClick={addExtra}>Add</button>
                  <datalist id="models">
                    {models.map((m) => <option key={m.id} value={m.id}>{`$${m.in.toFixed(2)} in / $${m.out.toFixed(2)} out per M`}</option>)}
                  </datalist>
                </div>

                <div className="row" style={{ marginTop: 4 }}>
                  <div style={{ flex: 1, minWidth: 200 }}>
                    <label>Voice</label>
                    <select value={voice} onChange={(e) => setVoice(e.target.value)}>
                      {config?.voices.map((v) => <option key={v}>{v}</option>)}
                    </select>
                  </div>
                  <div style={{ flex: 1, minWidth: 200 }}>
                    <label>Long videos</label>
                    <PartSelect value={partSeconds} onChange={setPartSeconds} />
                  </div>
                  <div style={{ flex: 1, minWidth: 200 }}><label>Auto fix</label>
                    <AutoFix value={autoFix} onChange={setAutoFix} /></div>
                  <div style={{ flex: 1, minWidth: 160 }}>
                    <label>Render quality</label>
                    <select value={quality} onChange={(e) => setQuality(e.target.value)}>
                      <option value="l">480p (fastest)</option>
                      <option value="m">720p</option>
                      <option value="h">1080p (slow)</option>
                    </select>
                  </div>
                </div>

                <div className="row" style={{ marginTop: 10 }}>
                  <button onClick={() => setShowPrompt(!showPrompt)}>{showPrompt ? "Hide" : "Show"} the prompt</button>
                  {prompt !== config?.prompt && <span className="chip queued">edited</span>}
                  {prompt !== config?.prompt && <button onClick={() => setPrompt(config?.prompt || "")}>Reset it</button>}
                </div>
                {showPrompt && <textarea className="mono" rows={18} value={prompt} onChange={(e) => setPrompt(e.target.value)} style={{ marginTop: 6 }} />}

                <div className="row" style={{ marginTop: 14 }}>
                  <button className="primary" disabled={busy || !narration.trim() || !picked.length} onClick={start}>
                    {busy ? "Starting…" : `Start: ${picked.length} model${picked.length === 1 ? "" : "s"}`}
                  </button>
                  {total > 0 && <span className="soft small">about <span className="money">{usd(total)}</span> for the calls (a guess: ~9k tokens of code each)</span>}
                </div>
              </div>
            ) : (
              <div className="card">
                <p className="soft small" style={{ marginTop: 0 }}>
                  Every model across every test. <b>First try</b>: its one call rendered with no fix or edit. <b>Rendered</b>: after any
                  fix. Rate the videos on a test&apos;s page to fill the quality column.
                </p>
                {summary.length === 0 ? <p className="soft">No finished job yet.</p> : (
                  <div style={{ overflowX: "auto" }}>
                    <table>
                      <thead><tr><th>Model</th><th className="num">Jobs</th><th className="num">First try</th><th className="num">Rendered</th>
                        <th className="num">Your rating</th><th className="num">Avg cost</th><th className="num">Drift</th><th className="num">Write time</th></tr></thead>
                      <tbody>
                        {summary.map((s) => (
                          <tr key={s.model}>
                            <td>{s.model}</td><td className="num">{s.jobs}</td>
                            <td className="num">{Math.round(s.first_try_rate * 100)}%</td>
                            <td className="num">{Math.round(s.rendered_rate * 100)}%</td>
                            <td className="num">{s.avg_rating != null ? `${s.avg_rating} ★ (${s.rated})` : "–"}</td>
                            <td className="num money">{usd(s.avg_cost)}</td>
                            <td className="num">{s.avg_drift != null ? `${s.avg_drift} s` : "–"}</td>
                            <td className="num">{s.avg_write_seconds != null ? `${s.avg_write_seconds} s` : "–"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
