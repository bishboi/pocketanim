"use client";

import { use, useCallback, useEffect, useMemo, useState } from "react";
import { api, secs, usd } from "@/lib/api";
import { AutoFix, PartSelect } from "@/lib/ui";
import type { BookVideo, BookView, Config, ModelInfo, Script } from "@/lib/types";

type Mode = "series" | "long" | "quick";
const WPM = 135;     // the voice's pace (pauses between lines included)
const words = (s: string) => s.split("\n").filter((l) => !l.trim().startsWith("#")).join(" ").split(/\s+/).filter(Boolean).length;
const mmss = (sec: number) => (sec < 60 ? `${Math.round(sec)} s` : `${Math.floor(sec / 60)}:${String(Math.round(sec % 60)).padStart(2, "0")} min`);

export default function BookPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [view, setView] = useState<BookView | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [err, setErr] = useState("");
  // the script form
  const [from, setFrom] = useState(1);
  const [to, setTo] = useState(1);
  const [model, setModel] = useState("");
  const [videos, setVideos] = useState(0);
  const [seconds, setSeconds] = useState(120);
  const [mode, setMode] = useState<Mode>("series");
  const [minutes, setMinutes] = useState(4);
  const [partSeconds, setPartSeconds] = useState(180);
  const [autoFix, setAutoFix] = useState(true);
  const [language, setLanguage] = useState("en");
  const [notes, setNotes] = useState("");
  const [preview, setPreview] = useState<string | null>(null);
  // the build settings (shared by every Build button)
  const [picked, setPicked] = useState<string[]>([]);
  const [extra, setExtra] = useState("");
  const [voice, setVoice] = useState("");
  const [quality, setQuality] = useState("m");

  const load = useCallback(() => api<BookView>(`books/${id}`).then((v) => { setView(v); setErr(""); return v; })
    .catch((e) => { setErr(e.message); return null; }), [id]);

  useEffect(() => {
    load().then((v) => { if (v && v.book.pages) setTo(Math.min(v.book.pages, 8)); });
    api<Config>("config").then((c) => { setConfig(c); setModel(c.script_model); setPicked(c.models); setVoice(c.voices.at(-1) || ""); })
      .catch((e) => setErr(e.message));
    fetch("/api/models").then((r) => r.json()).then(setModels).catch(() => {});
  }, [load]);

  const book = view?.book;
  const running = !!book && (book.status === "reading" || view!.busy || book.scripts.some((s) => s.status === "running"
    || s.videos.some((v) => v.test_info && v.test_info.status === "running")));
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [running, load]);
  const wasReading = book?.status;
  useEffect(() => { if (wasReading === "done" && book) setTo((t) => (t <= 1 ? Math.min(book.pages, 8) : t)); }, [wasReading]);  // eslint-disable-line

  const byId = useMemo(() => Object.fromEntries(models.map((m) => [m.id, m])), [models]);

  async function act(path: string, method = "POST", body?: unknown) {
    try {
      const r = await api<unknown>(`books/${id}${path}`, { method, body });
      await load();
      return r;
    } catch (e) {
      setErr((e as Error).message);
      return null;
    }
  }

  async function showPages() {
    if (preview != null) return setPreview(null);
    const r = await api<{ text: string }>(`books/${id}/pages?from=${from}&to=${to}`).catch((e) => ({ text: String(e.message) }));
    setPreview(r.text);
  }

  if (!book) return <div className="wrap">{err ? <div className="banner">{err}</div> : <p className="soft">Loading…</p>}</div>;
  const chars = preview?.length;
  const choices = Array.from(new Set([...(config?.models ?? []), ...picked]));
  const build = { models: picked, voice, quality, part_seconds: partSeconds, auto_fix: autoFix };

  return (
    <>
      <div className="top">
        <a href="/" className="soft">← home</a>
        <h1>{book.title}</h1>
        <span className={`chip ${book.status === "reading" ? "running" : book.status}`}>{book.status}</span>
        <span className="soft">{book.pages} pages</span>
        <span className="money" title="reading the PDF + writing scripts (the videos' costs are on their tests)">{usd(book.cost)}</span>
        <span style={{ flex: 1 }} />
        <a className="btn" href={`/pdf/${id}`} target="_blank" rel="noreferrer">The PDF</a>
        {book.status !== "reading" && <button onClick={() => act("/read")}>Read again</button>}
        <button onClick={() => { if (confirm("Delete this book? (its tests stay)")) api(`books/${id}`, { method: "DELETE" }).then(() => (window.location.href = "/")); }}>Delete</button>
      </div>
      <div className="wrap">
        {err && <div className="banner">{err}</div>}
        {config && !config.key && <div className="banner">No <code>OPENROUTER_API_KEY</code>: scripts and videos need it (harness_v5/.env.local).</div>}

        {book.status === "reading" && <div className="card"><p className="soft">Datalab is reading the PDF… (a few seconds to a few minutes)</p></div>}
        {book.status === "failed" && <div className="card"><div className="err">Reading failed: {book.read.error}</div></div>}

        {book.status === "done" && (
          <div className="grid2">
            <div className="card list">
              <h2>Sections</h2>
              <p className="soft small" style={{ marginTop: 0 }}>
                {book.read.cached ? "read before (Datalab's cached result, no cost)" : `read by Datalab in ${secs(book.read.seconds)}, ${usd(book.read.cost)}`}
                {" · "}{book.read.from_headings ? "from its headings" : "no headings: every few pages"}
              </p>
              {book.sections.map((s, i) => (
                <a key={i} className={`item ${s.from === from && s.to === to ? "sel" : ""}`} style={{ paddingLeft: 10 + s.level * 14 }}
                   onClick={(e) => { e.preventDefault(); setFrom(s.from); setTo(s.to); setPreview(null); }} href="#">
                  {s.title} <span className="soft small">p. {s.from}{s.to !== s.from ? `–${s.to}` : ""}</span>
                </a>
              ))}
            </div>

            <div>
              <div className="card">
                <h2>Write a transcript from these pages</h2>
                <div className="row">
                  <div style={{ width: 110 }}><label>From page</label>
                    <input type="number" min={1} max={book.pages} value={from} onChange={(e) => { setFrom(+e.target.value); setPreview(null); }} /></div>
                  <div style={{ width: 110 }}><label>To page</label>
                    <input type="number" min={1} max={book.pages} value={to} onChange={(e) => { setTo(+e.target.value); setPreview(null); }} /></div>
                  <div style={{ width: 290 }}><label>Length</label>
                    <select value={mode} onChange={(e) => { const m = e.target.value as Mode; setMode(m); setMinutes(m === "long" ? 8 : 4); setVideos(m === "quick" ? 3 : 0); }}>
                      <option value="series">several videos, each written by itself</option>
                      <option value="long">one long video (chapters)</option>
                      <option value="quick">quick: a few short videos, one call</option>
                    </select></div>
                  {mode === "quick" ? (<>
                    <div style={{ width: 110 }}><label>Videos (at most)</label>
                      <input type="number" min={1} max={12} value={videos} onChange={(e) => setVideos(+e.target.value)} /></div>
                    <div style={{ width: 120 }}><label>Seconds each</label>
                      <input type="number" min={15} max={600} step={15} value={seconds} onChange={(e) => setSeconds(+e.target.value)} /></div>
                  </>) : (<>
                    {mode === "series" && (
                      <div style={{ width: 120 }}><label>Videos</label>
                        <select value={videos} onChange={(e) => setVideos(+e.target.value)}>
                          <option value={0}>as needed</option>
                          {[1, 2, 3, 4, 5, 6, 8, 10, 12].map((n) => <option key={n} value={n}>{n}</option>)}
                        </select></div>
                    )}
                    <div style={{ width: 130 }}><label>{mode === "series" ? "Minutes each" : "Minutes"}</label>
                      <input type="number" min={1} max={30} step={0.5} value={minutes} onChange={(e) => setMinutes(+e.target.value)} /></div>
                  </>)}
                  <div style={{ flex: 1, minWidth: 180 }}><label>Language</label>
                    <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                      {config?.languages.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
                    </select></div>
                </div>
                <label>Script model</label>
                <input list="models" value={model} onChange={(e) => setModel(e.target.value)} placeholder={config?.script_model} />
                {byId[model] && <div className="soft small" style={{ marginTop: 2 }}>${byId[model].in.toFixed(2)} in / ${byId[model].out.toFixed(2)} out per M tokens</div>}
                <label>Your notes for the writer (optional)</label>
                <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. for 12-year-olds; skip the dates; focus on how the engine works" />
                <div className="row" style={{ marginTop: 12 }}>
                  <button className="primary" disabled={view!.busy || from > to} onClick={() => act("/scripts", "POST", { from, to, model, videos, seconds, notes, language, mode, minutes })}>
                    {view!.busy ? "Writing…" : "Write the transcript"}
                  </button>
                  <button onClick={showPages}>{preview != null ? "Hide the pages" : "Show the pages' text"}</button>
                  <span className="soft small">pages {from}–{to}{chars != null ? ` · ${chars.toLocaleString()} characters` : ""}</span>
                </div>
                {preview != null && <pre className="lines" style={{ whiteSpace: "pre-wrap", maxHeight: 360, marginTop: 8 }}>{preview}</pre>}
              </div>

              <div className="card">
                <h2>How the videos are built</h2>
                <p className="soft small" style={{ marginTop: 0 }}>Each video&apos;s narration becomes a test: spoken once, then every model below writes the whole video (a long one in parts of the length set, each part by its own call).</p>
                <div className="picked">
                  {choices.map((m) => (
                    <span key={m} className={`chip ${picked.includes(m) ? "on" : ""}`}
                          onClick={() => setPicked((p) => (p.includes(m) ? p.filter((x) => x !== m) : [...p, m]))}>{m}</span>
                  ))}
                </div>
                <div className="row" style={{ marginTop: 6, flexWrap: "nowrap" }}>
                  <input list="models" value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="add a model: provider/model"
                         onKeyDown={(e) => { if (e.key === "Enter" && extra.trim()) { setPicked([...new Set([...picked, extra.trim()])]); setExtra(""); } }} />
                  <button onClick={() => { if (extra.trim()) { setPicked([...new Set([...picked, extra.trim()])]); setExtra(""); } }}>Add</button>
                </div>
                <div className="row">
                  <div style={{ flex: 1, minWidth: 180 }}><label>Voice</label>
                    <select value={voice} onChange={(e) => setVoice(e.target.value)}>{config?.voices.map((v) => <option key={v}>{v}</option>)}</select></div>
                  <div style={{ flex: 1, minWidth: 180 }}><label>Long videos</label>
                    <PartSelect value={partSeconds} onChange={setPartSeconds} /></div>
                  <div style={{ flex: 1, minWidth: 200 }}><label>Auto fix</label>
                    <AutoFix value={autoFix} onChange={setAutoFix} /></div>
                  <div style={{ flex: 1, minWidth: 140 }}><label>Render quality</label>
                    <select value={quality} onChange={(e) => setQuality(e.target.value)}>
                      <option value="l">480p (fastest)</option><option value="m">720p</option><option value="h">1080p (slow)</option>
                    </select></div>
                </div>
              </div>
              <datalist id="models">{models.map((m) => <option key={m.id} value={m.id}>{`$${m.in.toFixed(2)} / $${m.out.toFixed(2)} per M`}</option>)}</datalist>

              {[...book.scripts].reverse().map((s) => (
                <ScriptCard key={s.id} s={s} act={act} build={build} canBuild={picked.length > 0} />
              ))}
            </div>
          </div>
        )}
      </div>
    </>
  );
}

function ScriptCard({ s, act, build, canBuild }: {
  s: Script; act: (path: string, method?: string, body?: unknown) => Promise<unknown>;
  build: { models: string[]; voice: string; quality: string }; canBuild: boolean;
}) {
  const unbuilt = s.videos.filter((v) => !v.test).length;
  return (
    <div className="card">
      <div className="row spread">
        <h2 style={{ margin: 0 }}>{s.title} <span className="soft small">p. {s.from}–{s.to}</span></h2>
        <span className={`chip ${s.status === "running" ? "writing" : s.status}`}>{s.status === "running" ? "writing…" : s.status}</span>
      </div>
      <div className="stats">
        <span>{s.settings.model}</span>
        <span>{s.settings.long ? `one long video, ${s.settings.minutes} min asked`
          : s.settings.mode === "series" ? `${s.settings.videos || "as many"} video${s.settings.videos === 1 ? "" : "s"} × ~${s.settings.minutes} min asked`
          : `${s.settings.videos} × ${s.settings.seconds} s asked`}</span>
        {s.calls && <span>{s.calls.length} calls</span>}
        {s.chapters && <span>{s.chapters.length} chapters</span>}
        {s.settings.language !== "en" && <span>{s.settings.language}</span>}
        {s.cost != null && <span>cost <b className="money">{usd(s.cost)}</b></span>}
        {s.tokens_in != null && <span>tokens {s.tokens_in?.toLocaleString()} in / {s.tokens_out?.toLocaleString()} out</span>}
        {s.seconds != null && <span>took {secs(s.seconds)}</span>}
        {s.settings.notes && <span>notes: {s.settings.notes}</span>}
      </div>
      {s.error && <div className="err">{s.error}</div>}
      {s.status === "failed" && (
        <div className="row" style={{ marginTop: 8 }}><button onClick={() => act(`/scripts/${s.id}`, "DELETE")}>Remove</button></div>
      )}
      {s.status === "done" && (
        <div className="row" style={{ marginBottom: 8 }}>
          {unbuilt > 0 && <button className="primary" disabled={!canBuild} onClick={() => act(`/scripts/${s.id}/build`, "POST", build)}>
            Build {unbuilt === s.videos.length ? "all" : `the ${unbuilt} left`} ({unbuilt} test{unbuilt === 1 ? "" : "s"} × {build.models.length} model{build.models.length === 1 ? "" : "s"})
          </button>}
          <button onClick={() => { if (confirm("Remove this transcript? (tests built from it stay)")) act(`/scripts/${s.id}`, "DELETE"); }}>Remove</button>
        </div>
      )}
      {s.videos.map((v, k) => <VideoEdit key={k} sid={s.id} k={k} v={v} act={act} build={build} canBuild={canBuild} />)}
    </div>
  );
}

function VideoEdit({ sid, k, v, act, build, canBuild }: {
  sid: string; k: number; v: BookVideo; act: (path: string, method?: string, body?: unknown) => Promise<unknown>;
  build: { models: string[]; voice: string; quality: string }; canBuild: boolean;
}) {
  const [title, setTitle] = useState(v.title);
  const [text, setText] = useState(v.narration);
  useEffect(() => { setTitle(v.title); setText(v.narration); }, [v.title, v.narration]);
  const dirty = title !== v.title || text !== v.narration;
  const n = words(text);
  const ti = v.test_info;
  return (
    <div className="video-edit">
      <div className="row" style={{ flexWrap: "nowrap" }}>
        <span className="soft">{k + 1}.</span>
        <input value={title} onChange={(e) => setTitle(e.target.value)} style={{ fontWeight: 600 }} />
      </div>
      {v.plan && <div className="soft small" style={{ margin: "4px 0 0 22px" }}>{v.plan}</div>}
      <textarea rows={Math.min(12, Math.max(4, text.split("\n").length + 1))} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="row">
        <span className="soft small">
          {n} words ≈ {mmss((n / WPM) * 60)}
          {v.target_words ? <> of ~{mmss((v.target_words / WPM) * 60)} asked{n < 0.8 * v.target_words ? <b style={{ color: "var(--warn)" }}> (short)</b> : n > 1.4 * v.target_words ? <b style={{ color: "var(--warn)" }}> (long)</b> : ""}</> : ""}
          {v.expanded ? " · lengthened once" : ""} · {text.split("\n").filter((l) => l.trim() && !l.trim().startsWith("#")).length} lines
        </span>
        {dirty && <button onClick={() => act(`/scripts/${sid}/videos/${k}`, "PUT", { title, narration: text })}>Save the edit</button>}
        <span style={{ flex: 1 }} />
        {v.test && ti && (
          <a href={`/t/${v.test}`}>
            <span className={`chip ${ti.status}`}>{ti.status}</span> {ti.rendered}/{ti.models} rendered · <span className="money">{usd(ti.cost)}</span> → the test
          </a>
        )}
        <button disabled={!canBuild || dirty} title={dirty ? "save the edit first" : ""}
                onClick={() => act(`/scripts/${sid}/build`, "POST", { ...build, video: k })}>
          {v.test ? "Build again" : "Build this video"}
        </button>
      </div>
    </div>
  );
}
