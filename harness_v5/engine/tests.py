"""Tests: one narration, spoken once, and a job per model, each writing the whole video in one call and rendered as
written, all at once (the model calls in parallel; renders V5_RENDER_JOBS at a time). Each test lives in
harness_v5/runs/<id>/: test.json, narration.txt, voice.wav, words.json, and a folder per job (scene.py, answer.md,
render.log, video.mp4, frames.jpg, attempts/).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from pathlib import Path

import freeform as F

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
V3 = ROOT.parent / "harness_v3"
_lock = threading.Lock()
_renders = threading.Semaphore(max(1, int(os.environ.get("V5_RENDER_JOBS", str(max(1, (os.cpu_count() or 2) // 2))))))
_procs: dict[str, set] = {}          # a test's running processes (renders, the voice): killed by Stop
_stop: set[str] = set()


def tdir(tid: str) -> Path:
    return RUNS / tid


def load(tid: str) -> dict:
    return json.loads((tdir(tid) / "test.json").read_text())


def save(t: dict) -> None:
    with _lock:
        p = tdir(t["id"]) / "test.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(t, indent=1))
        tmp.replace(p)


def update(tid: str, fn) -> dict:
    """Changes a test under the lock (jobs run in their own threads)."""
    with _lock:
        p = tdir(tid) / "test.json"
        t = json.loads(p.read_text())
        fn(t)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(t, indent=1))
        tmp.replace(p)
        return t


def job_of(t: dict, jid: str) -> dict:
    return next(j for j in t["jobs"] if j["id"] == jid)


def all_tests() -> list[dict]:
    out = []
    for f in sorted(RUNS.glob("*/test.json"), reverse=True):
        try:
            t = json.loads(f.read_text())
        except ValueError:
            continue
        out.append({"id": t["id"], "title": t["title"], "created": t["created"], "status": status(t),
                    "cost": round(sum(j.get("cost") or 0 for j in t["jobs"]), 4), "models": len(t["jobs"]),
                    "rendered": sum(1 for j in t["jobs"] if j.get("status") == "done")})
    return out


def status(t: dict) -> str:
    if t.get("voice", {}).get("status") in ("running",) or any(j["status"] in ("queued", "writing", "rendering")
                                                                for j in t["jobs"]):
        return "running"
    if t.get("voice", {}).get("status") == "failed":
        return "failed"
    return "done"


def voices() -> list[str]:
    out = [p.stem for p in sorted((V3 / ".cache" / "voices").glob("*.onnx")) if p.stem.startswith("en_")]
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        out = [f"gemini:{v}" for v in ("Kore", "Charon", "Puck", "Aoede", "Fenrir", "Leda")] + out
    return out or ["en_US-ryan-high"]


# -- a test -------------------------------------------------------------------------------------------------------------

def create(body: dict) -> dict:
    narration = str(body.get("narration") or "").strip()
    models = [m.strip() for m in body.get("models") or [] if str(m).strip()]
    if not narration:
        raise ValueError("the narration is empty")
    if not models:
        raise ValueError("pick at least one model")
    tid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    d = tdir(tid)
    d.mkdir(parents=True)
    (d / "narration.txt").write_text(narration + "\n")
    t = {"id": tid, "title": str(body.get("title") or "").strip() or narration.split("\n")[0][:60],
         "created": time.time(), "voice_name": body.get("voice") or voices()[-1],
         "language": body.get("language") or "en", "quality": body.get("quality") if body.get("quality") in ("l", "m", "h") else "m",
         "prompt": str(body.get("prompt") or "").strip() or F.PROMPT, "voice": {"status": "waiting"},
         "jobs": [{"id": f"j{k + 1}", "model": m, "status": "queued", "attempts": [], "rating": None, "notes": ""}
                  for k, m in enumerate(dict.fromkeys(models))]}
    save(t)
    threading.Thread(target=_run, args=(tid,), daemon=True).start()
    return t


def _run(tid: str) -> None:
    t = load(tid)
    d = tdir(tid)
    update(tid, lambda t: t.update(voice={"status": "running", "started": time.time()}))
    try:
        cmd = [F.PYTHON, str(V3 / "engine" / "voice.py"), str(d / "narration.txt"), str(d), "--voice", t["voice_name"],
               "--speed", "1.22", "--pause", "0.85", "--language", t.get("language") or "en"]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=str(V3 / "engine"))
        _procs.setdefault(tid, set()).add(p)
        out, _ = p.communicate()
        _procs[tid].discard(p)
        if p.returncode != 0 or not (d / "words.json").exists():
            raise RuntimeError("\n".join((out or "").strip().splitlines()[-8:]) or "the voice failed")
        w = json.loads((d / "words.json").read_text())
        update(tid, lambda t: t.update(voice={"status": "done", "seconds": w["seconds"], "lines": len(w["lines"]),
                                              "took": round(time.time() - t["voice"]["started"], 1)}))
    except Exception as e:  # noqa: BLE001
        update(tid, lambda t: (t.update(voice={"status": "failed", "error": str(e)[-1500:]}),
                               [j.update(status="failed", error="no voice") for j in t["jobs"]]))
        return
    for j in t["jobs"]:
        threading.Thread(target=write, args=(tid, j["id"]), daemon=True).start()


def write(tid: str, jid: str, fix: bool = False) -> None:
    """A job's code: written whole in one call (or, `fix`, one more call with the last error), then rendered."""
    d = tdir(tid)
    jd = d / jid
    jd.mkdir(exist_ok=True)
    t = load(tid)
    j = job_of(t, jid)
    words = json.loads((d / "words.json").read_text())
    messages = [{"role": "system", "content": t["prompt"]}, {"role": "user", "content": F.narration_message(words)}]
    if fix:
        messages += [{"role": "assistant", "content": (jd / "answer.md").read_text()},
                     {"role": "user", "content": F.FIX.format(error=j.get("error") or "")}]
    update(tid, lambda t: job_of(t, jid).update(status="writing", error=None, started=time.time()))
    try:
        text, usage, secs = F.chat(j["model"], messages)
    except Exception as e:  # noqa: BLE001
        update(tid, lambda t: job_of(t, jid).update(status="failed", stage="call", error=str(e)[:1500]))
        return
    att = {"kind": "fix" if fix else "write", "cost": usage.get("cost") or 0, "tokens_in": usage.get("prompt_tokens"),
           "tokens_out": usage.get("completion_tokens"), "seconds": round(secs, 1), "at": time.time()}
    (jd / "attempts").mkdir(exist_ok=True)
    n = len(j["attempts"]) + 1
    (jd / "attempts" / f"{n}-answer.md").write_text(text)
    (jd / "answer.md").write_text(text)
    code = F.code_of(text)
    (jd / "scene.py").write_text(code)
    (jd / "attempts" / f"{n}-scene.py").write_text(code)

    def put(t):
        jj = job_of(t, jid)
        jj["attempts"].append(att)
        jj.update(cost=round(sum(a["cost"] or 0 for a in jj["attempts"]), 6), lines=len(code.splitlines()),
                  fixed=jj.get("fixed") or fix, edited=False)
    update(tid, put)
    render_job(tid, jid)


def render_job(tid: str, jid: str) -> None:
    d = tdir(tid)
    jd = d / jid
    code = (jd / "scene.py").read_text()
    why, scene = F.check(code)
    if why:
        def bad(t):
            jj = job_of(t, jid)
            jj.update(status="failed", stage="check", error=why)
            _settle_first(jj, False)
        update(tid, bad)
        return
    update(tid, lambda t: job_of(t, jid).update(status="rendering", stage="render"))
    with _renders:
        if tid in _stop:
            update(tid, lambda t: job_of(t, jid).update(status="stopped", error="stopped"))
            return
        t = load(tid)
        try:
            r = F.render(jd, scene, t["quality"], d / "voice.wav", _procs.setdefault(tid, set()))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            r = {"ok": False, "seconds": 0, "error": str(e)[:1500]}
    voice_s = load(tid)["voice"].get("seconds") or 0

    def put(t):
        jj = job_of(t, jid)
        jj["render_seconds"] = r["seconds"]
        if r["ok"]:
            jj.update(status="done", stage="done", error=None, video_seconds=r["video_seconds"],
                      drift=round(r["video_seconds"] - voice_s, 2))
        else:
            jj.update(status="failed", stage="render", error=r["error"])
        _settle_first(jj, r["ok"])
    update(tid, put)


def _settle_first(j: dict, ok: bool) -> None:
    """Whether the model's one pass worked, settled once: by its first answer, before any fix or hand edit."""
    if "first_try" not in j and len(j["attempts"]) == 1 and not j.get("edited"):
        j["first_try"] = ok


def fix_once(tid: str, jid: str) -> None:
    t = load(tid)
    j = job_of(t, jid)
    if j["status"] in ("writing", "rendering", "queued"):
        raise RuntimeError("this job is still running")
    threading.Thread(target=write, args=(tid, jid, True), daemon=True).start()


def save_code(tid: str, jid: str, code: str) -> None:
    """A hand edit, rendered with no model call (said so on the job)."""
    jd = tdir(tid) / jid
    jd.mkdir(exist_ok=True)
    (jd / "scene.py").write_text(code)
    update(tid, lambda t: job_of(t, jid).update(edited=True, lines=len(code.splitlines())))
    threading.Thread(target=render_job, args=(tid, jid), daemon=True).start()


def rate(tid: str, jid: str, rating, notes: str) -> None:
    update(tid, lambda t: job_of(t, jid).update(rating=int(rating) if rating not in (None, "") else None,
                                               notes=str(notes or "")[:2000]))


def add_models(tid: str, models: list[str]) -> None:
    """More models on a test already spoken."""
    have = {j["model"] for j in load(tid)["jobs"]}
    new = [m for m in dict.fromkeys(models) if m and m not in have]

    def put(t):
        k = len(t["jobs"])
        for i, m in enumerate(new):
            t["jobs"].append({"id": f"j{k + i + 1}", "model": m, "status": "queued", "attempts": [], "rating": None,
                              "notes": ""})
    t = update(tid, put)
    for j in t["jobs"][-len(new):] if new else []:
        threading.Thread(target=write, args=(tid, j["id"]), daemon=True).start()


def stop(tid: str) -> None:
    _stop.add(tid)
    for p in list(_procs.get(tid, ())):
        try:
            p.kill()
        except Exception:  # noqa: BLE001
            pass

    def put(t):
        for j in t["jobs"]:
            if j["status"] in ("queued", "writing", "rendering"):
                j.update(status="stopped", error="stopped")
        if t["voice"].get("status") == "running":
            t["voice"]["status"] = "failed"
            t["voice"]["error"] = "stopped"
    update(tid, put)


def delete(tid: str) -> None:
    stop(tid)
    shutil.rmtree(tdir(tid), ignore_errors=True)


def summary() -> list[dict]:
    """Every model across every test: how often its one pass rendered, after one fix, its cost and your ratings."""
    by: dict[str, dict] = {}
    for f in RUNS.glob("*/test.json"):
        try:
            t = json.loads(f.read_text())
        except ValueError:
            continue
        for j in t["jobs"]:
            if j["status"] in ("queued", "writing", "rendering"):
                continue
            s = by.setdefault(j["model"], {"model": j["model"], "jobs": 0, "first_try": 0, "after_fix": 0, "cost": 0.0,
                                           "ratings": [], "drift": [], "write_seconds": []})
            s["jobs"] += 1
            s["first_try"] += 1 if j.get("first_try") else 0
            s["after_fix"] += 1 if j["status"] == "done" else 0
            s["cost"] += j.get("cost") or 0
            if j.get("rating"):
                s["ratings"].append(j["rating"])
            if j.get("drift") is not None:
                s["drift"].append(abs(j["drift"]))
            if j["attempts"]:
                s["write_seconds"].append(j["attempts"][0].get("seconds") or 0)
    out = []
    for s in by.values():
        n = s["jobs"] or 1
        out.append({"model": s["model"], "jobs": s["jobs"], "first_try_rate": round(s["first_try"] / n, 2),
                    "rendered_rate": round(s["after_fix"] / n, 2), "avg_cost": round(s["cost"] / n, 4),
                    "avg_rating": round(sum(s["ratings"]) / len(s["ratings"]), 2) if s["ratings"] else None,
                    "rated": len(s["ratings"]),
                    "avg_drift": round(sum(s["drift"]) / len(s["drift"]), 2) if s["drift"] else None,
                    "avg_write_seconds": round(sum(s["write_seconds"]) / len(s["write_seconds"]), 1) if s["write_seconds"] else None})
    return sorted(out, key=lambda s: (-(s["avg_rating"] or 0), -s["first_try_rate"]))


def restore() -> None:
    """At start: jobs a restart left half done are marked stopped (Fix once or a re-render picks them up)."""
    if not RUNS.exists():
        return
    for f in RUNS.glob("*/test.json"):
        try:
            t = json.loads(f.read_text())
        except ValueError:
            continue
        changed = False
        for j in t["jobs"]:
            if j["status"] in ("queued", "writing", "rendering"):
                j.update(status="stopped", error="the server restarted")
                changed = True
        if t.get("voice", {}).get("status") == "running":
            t["voice"].update(status="failed", error="the server restarted")
            changed = True
        if changed:
            f.write_text(json.dumps(t, indent=1))
