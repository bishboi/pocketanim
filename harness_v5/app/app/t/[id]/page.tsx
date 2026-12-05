"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import { api, secs, usd } from "@/lib/api";
import type { Job, ModelInfo, TestView } from "@/lib/types";

const RUNNING = new Set(["queued", "writing", "rendering"]);

type Modal = { title: string; text: string; edit?: { jid: string; part?: number } } | null;

export default function TestPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [view, setView] = useState<TestView | null>(null);
  const [err, setErr] = useState("");
  const [modal, setModal] = useState<Modal>(null);
  const [adding, setAdding] = useState("");
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [stamp, setStamp] = useState(Date.now());
  const [defaultPrompt, setDefaultPrompt] = useState<string | null>(null);
  const videos = useRef<Record<string, HTMLVideoElement | null>>({});

  const load = useCallback(() => api<TestView>(`tests/${id}`).then((v) => { setView(v); setErr(""); }).catch((e) => setErr(e.message)), [id]);

  useEffect(() => { load(); fetch("/api/models").then((r) => r.json()).then(setModels).catch(() => {});
    api<{ prompt: string }>("config").then((c) => setDefaultPrompt(c.prompt)).catch(() => {}); }, [load]);

  const running = !!view && (view.status === "running" || view.test.voice.status === "running" || view.test.jobs.some((j) => RUNNING.has(j.status)));
  const sig = view?.test.jobs.map((j) => `${j.id}:${j.status}:${j.attempts.length}`).join(",");
  useEffect(() => { setStamp(Date.now()); }, [sig]);           // fresh video/frames urls when a job changes
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [running, load]);

  async function act(path: string, method = "POST", body?: unknown) {
    try {
      await api(`tests/${id}/${path}`, { method, body });
      await load();
    } catch (e) {
      setErr((e as Error).message);
    }
  }

  async function show(title: string, file: string, edit?: { jid: string; part?: number }) {
    const r = await fetch(`/files/${id}/${file}?t=${Date.now()}`);
    setModal({ title, text: r.ok ? await r.text() : `(${r.status}: nothing there yet)`, edit });
  }

  function playAll() {
    const vs = Object.values(videos.current).filter(Boolean) as HTMLVideoElement[];
    vs.forEach((v, i) => { v.currentTime = 0; v.muted = i !== 0; v.play().catch(() => {}); });
  }

  if (!view) return <div className="wrap">{err ? <div className="banner">{err}</div> : <p className="soft">Loading…</p>}</div>;
  const t = view.test;
  const cost = t.jobs.reduce((s, j) => s + (j.cost || 0), 0);
  const anyVideo = t.jobs.some((j) => j.has_video);

  return (
    <>
      <div className="top">
        <a href="/" className="soft">← tests</a>
        <h1>{t.title}</h1>
        {t.book && <a href={`/b/${t.book.id}`} className="small">from {t.book.title}, p. {t.book.pages}</a>}
        <span className={`chip ${view.status}`}>{view.status}</span>
        <span className="money">{usd(cost)}</span>
        <span style={{ flex: 1 }} />
        {running && <button onClick={() => act("stop")}>Stop</button>}
        <button onClick={() => { if (confirm("Delete this test and its videos?")) api(`tests/${id}`, { method: "DELETE" }).then(() => (window.location.href = "/")); }}>Delete</button>
      </div>
      <div className="wrap">
        {err && <div className="banner">{err}</div>}

        <div className="card">
          <div className="row spread">
            <h2 style={{ margin: 0 }}>Narration</h2>
            <span className="soft small">
              voice {t.voice_name} · {t.quality === "l" ? "480p" : t.quality === "h" ? "1080p" : "720p"} ·{" "}
              {t.voice.status === "done" ? `${secs(view.seconds)} spoken` : `voice: ${t.voice.status}`}
              {defaultPrompt != null && t.prompt && t.prompt !== defaultPrompt ? " · its own prompt" : ""}
              {t.parts ? ` · in ${t.parts.length} parts of ~${Math.round((view.seconds || 0) / t.parts.length)} s` : ""}
              {t.auto_fix === false ? " · no auto fix" : " · auto fix on"}
            </span>
          </div>
          {t.voice.status === "failed" && <div className="err">{t.voice.error}</div>}
          {view.lines ? (
            <div className="lines">
              {view.lines.map((l, i) => <div key={i}><span className="soft mono">{l.start.toFixed(1)}–{l.end.toFixed(1)}</span> {l.text}</div>)}
            </div>
          ) : <pre className="lines">{view.narration}</pre>}
          {t.voice.status === "done" && (
            <div className="row" style={{ marginTop: 8 }}>
              <audio controls src={`/files/${id}/voice.wav`} style={{ height: 32 }} />
              {anyVideo && <button onClick={playAll}>Play all videos together</button>}
            </div>
          )}
        </div>

        <div className="row" style={{ margin: "12px 0" }}>
          <input list="models" value={adding} onChange={(e) => setAdding(e.target.value)} placeholder="another model on this narration: provider/model" style={{ maxWidth: 420 }} />
          <datalist id="models">{models.map((m) => <option key={m.id} value={m.id}>{`$${m.in.toFixed(2)} / $${m.out.toFixed(2)} per M`}</option>)}</datalist>
          <button disabled={!adding.trim()} onClick={() => { act("models", "POST", { models: [adding.trim()] }); setAdding(""); }}>Add model</button>
        </div>

        <div className="jobs">
          {t.jobs.map((j) => (
            <JobCard key={j.id} tid={id} j={j} stamp={stamp} voiceSeconds={view.seconds}
                     setVideo={(v) => (videos.current[j.id] = v)} act={act} show={show} />
          ))}
        </div>
      </div>

      {modal && (
        <div className="modal" onClick={() => setModal(null)}>
          <div className="card" onClick={(e) => e.stopPropagation()}>
            <div className="row spread">
              <h2 style={{ margin: 0 }}>{modal.title}</h2>
              <div className="row">
                {modal.edit && (
                  <button className="primary" onClick={async () => { const { jid, part } = modal.edit!; setModal(null); await act(`jobs/${jid}/code`, "PUT", { code: modal.text, part }); }}>
                    Save &amp; render (a hand edit)
                  </button>
                )}
                <button onClick={() => setModal(null)}>Close</button>
              </div>
            </div>
            <textarea className="mono" readOnly={!modal.edit} value={modal.text} spellCheck={false}
                      onChange={(e) => setModal({ ...modal, text: e.target.value })} />
          </div>
        </div>
      )}
    </>
  );
}

function JobCard({ tid, j, stamp, voiceSeconds, setVideo, act, show }: {
  tid: string; j: Job; stamp: number; voiceSeconds: number | null;
  setVideo: (v: HTMLVideoElement | null) => void;
  act: (path: string, method?: string, body?: unknown) => Promise<void>;
  show: (title: string, file: string, edit?: { jid: string; part?: number }) => Promise<void>;
}) {
  const [notes, setNotes] = useState(j.notes || "");
  useEffect(() => setNotes(j.notes || ""), [j.notes]);
  const busy = RUNNING.has(j.status);
  const write = j.attempts.find((a) => a.kind === "write");
  const tin = j.attempts.reduce((s, a) => s + (a.tokens_in || 0), 0);
  const tout = j.attempts.reduce((s, a) => s + (a.tokens_out || 0), 0);
  const base = `/files/${tid}/${j.id}`;

  return (
    <div className="card job">
      <div className="row spread">
        <b style={{ wordBreak: "break-all" }}>{j.model}</b>
        <span className={`chip ${j.status}`}>{j.status === "writing" || j.status === "rendering" ? `${j.status}…` : j.status}</span>
      </div>
      <div className="row small" style={{ margin: "6px 0" }}>
        {j.first_try != null && <span className={`chip ${j.first_try ? "yes" : "no"}`}>first try: {j.first_try ? "yes" : "no"}</span>}
        {j.fixed && <span className="chip queued">fixed by a call</span>}
        {j.edited && <span className="chip queued">hand edited</span>}
        {j.repaired && j.repaired.length > 0 && <span className="chip queued" title={j.repaired.join("\n")}>syntax mended (no call)</span>}
      </div>

      {j.has_video && !busy ? (
        <video ref={setVideo} controls preload="metadata" src={`${base}/video.mp4?t=${stamp}`} />
      ) : j.error && !busy ? (
        <div className="err"><b>Failed at the {j.stage}:</b>{"\n"}{j.error}</div>
      ) : (
        <div className="placeholder soft">{busy ? (j.status === "writing" ? "the model is writing the scene…" : j.status === "rendering" ? "rendering…" : "waiting…") : "no video"}</div>
      )}
      {j.has_frames && !busy && <img className="frames" src={`${base}/frames.jpg?t=${stamp}`} alt="frames across the video" />}

      <div className="stats small">
        <span>cost <b className="money">{usd(j.cost)}</b></span>
        <span>tokens {tin.toLocaleString()} in / {tout.toLocaleString()} out</span>
        <span>writing {secs(write?.seconds)}</span>
        <span>render {secs(j.render_seconds)}</span>
        <span>{j.lines ?? "–"} lines of code</span>
        <span title="the video's length minus the voice's">
          drift {j.drift != null ? `${j.drift > 0 ? "+" : ""}${j.drift.toFixed(1)} s` : "–"}
          {j.video_seconds != null && voiceSeconds != null ? ` (${j.video_seconds.toFixed(1)} of ${voiceSeconds.toFixed(1)} s)` : ""}
        </span>
        {j.attempts.length > 1 && <span>{j.attempts.length} calls</span>}
        {j.parts && <span>{j.parts.length} parts</span>}
        {j.attempts.some((a) => a.continued) && <span title="answers cut off at the length limit, continued">{j.attempts.reduce((s, a) => s + (a.continued || 0), 0)} continued</span>}
      </div>

      {j.parts && (
        <div className="parts">
          {j.parts.map((p) => {
            const pf = `${j.id}/parts/${p.k}`;
            const pbusy = ["queued", "writing", "rendering"].includes(p.status);
            return (
              <div key={p.k} className="part">
                <div className="row" style={{ flexWrap: "nowrap" }}>
                  <b>part {p.k}</b>
                  <span className="soft small">{p.start.toFixed(0)}–{p.end.toFixed(0)} s</span>
                  <span className={`chip ${p.status === "written" ? "rendering" : p.status}`}>{pbusy ? `${p.status}…` : p.status}</span>
                  {p.fixed && <span className="chip queued">fixed</span>}
                  {p.edited && <span className="chip queued">edited</span>}
                  {p.repaired && p.repaired.length > 0 && <span className="chip queued" title={p.repaired.join("\n")}>mended</span>}
                  <span style={{ flex: 1 }} />
                  <span className="soft small">{p.lines ?? "–"} lines · {usd(p.cost)}{p.drift != null ? ` · ${p.drift > 0 ? "+" : ""}${p.drift.toFixed(1)} s` : ""}</span>
                </div>
                {p.error && !pbusy && <div className="err" style={{ maxHeight: 110, marginTop: 4 }}>{p.stage ? `at the ${p.stage}: ` : ""}{p.error}</div>}
                {!pbusy && (
                  <div className="row small" style={{ marginTop: 4 }}>
                    {p.has_code && <button onClick={() => show(`${j.model} · part ${p.k}: scene.py`, `${pf}/scene.py`, busy ? undefined : { jid: j.id, part: p.k })}>{busy ? "Code" : "Edit code"}</button>}
                    {j.attempts.some((a) => a.part === p.k) && <button onClick={() => show(`${j.model} · part ${p.k}: the answer`, `${pf}/answer.md`)}>Answer</button>}
                    {(p.stage === "render" || p.status === "done") && <button onClick={() => show(`${j.model} · part ${p.k}: render log`, `${pf}/render.log`)}>Log</button>}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <div className="row" style={{ marginTop: 8 }}>
        {j.parts && !busy && j.parts.some((p) => p.status === "failed") && (
          <button className="primary" onClick={() => act(`jobs/${j.id}/fix`)}>
            Fix the failed parts ({j.parts.filter((p) => p.status === "failed").length} call{j.parts.filter((p) => p.status === "failed").length === 1 ? "" : "s"})
          </button>
        )}
        {!j.parts && (j.status === "failed" || j.status === "stopped") && j.stage !== "call" && <button className="primary" onClick={() => act(`jobs/${j.id}/fix`)}>Fix once (1 call)</button>}
        {!j.parts && (j.status === "failed" || j.status === "stopped") && j.stage === "call" && <button onClick={() => act(`jobs/${j.id}/fix`)}>Call again</button>}
        {j.has_code && !busy && <button onClick={() => act(`jobs/${j.id}/render`)}
                                         title={j.parts ? "the parts whose video is missing or older than their code, then the join" : ""}>
          {j.parts ? "Render what is missing" : "Re-render"}</button>}
        {j.parts && j.has_code && !busy && <button onClick={() => { if (confirm("Render every part again?")) act(`jobs/${j.id}/render`, "POST", { force: true }); }}>Re-render all</button>}
        {!j.parts && j.has_code && <button onClick={() => show(`${j.model}: scene.py`, `${j.id}/scene.py`, busy ? undefined : { jid: j.id })}>{busy ? "Code" : "Edit code"}</button>}
        {!j.parts && j.attempts.length > 0 && <button onClick={() => show(`${j.model}: the answer`, `${j.id}/answer.md`)}>Answer</button>}
        {!j.parts && (j.stage === "render" || j.status === "done") && <button onClick={() => show(`${j.model}: render log`, `${j.id}/render.log`)}>Log</button>}
        {j.has_video && !busy && <a className="btn" href={`${base}/video.mp4?download=1`}>Download MP4</a>}
      </div>

      {!busy && (j.attempts.length > 0 || j.has_code) && (
        <div style={{ marginTop: 10 }}>
          <div className="stars">
            {[1, 2, 3, 4, 5].map((n) => (
              <span key={n} className={j.rating && n <= j.rating ? "on" : ""} title={`${n} of 5`}
                    onClick={() => act(`jobs/${j.id}/rate`, "POST", { rating: n === j.rating ? null : n, notes })}>★</span>
            ))}
            <span className="soft small">{j.rating ? `${j.rating}/5` : "rate it"}</span>
          </div>
          <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="notes: what's good, what's broken"
                 onBlur={() => notes !== (j.notes || "") && act(`jobs/${j.id}/rate`, "POST", { rating: j.rating, notes })} />
        </div>
      )}
    </div>
  );
}
