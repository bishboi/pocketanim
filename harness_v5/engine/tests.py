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
         # a long voice made in parts (each written by its own call), `seconds` about each; 0: always one pass
         "split": {"seconds": _part_seconds(body.get("part_seconds"))},
         # a job (or a part) that fails at the check or the render gets one fix call by itself (counted as a fix:
         # the first try stays as it was); off: nothing is mended unless asked
         "auto_fix": body.get("auto_fix") is not False,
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
                                              "took": round(time.time() - t["voice"]["started"], 1)},
                                       parts=_split(t, w)))
    except Exception as e:  # noqa: BLE001
        update(tid, lambda t: (t.update(voice={"status": "failed", "error": str(e)[-1500:]}),
                               [j.update(status="failed", error="no voice") for j in t["jobs"]]))
        return
    for j in t["jobs"]:
        threading.Thread(target=write, args=(tid, j["id"]), daemon=True).start()


def write(tid: str, jid: str, fix: bool = False) -> None:
    """A job's code: written whole in one call (or, `fix`, one more call with the last error), then rendered. A test
    in parts: each part written by its own call (write_parts)."""
    if load(tid).get("parts"):
        return write_parts(tid, jid, fix)
    d = tdir(tid)
    jd = d / jid
    jd.mkdir(exist_ok=True)
    t = load(tid)
    j = job_of(t, jid)
    words = json.loads((d / "words.json").read_text())
    messages = [{"role": "system", "content": t["prompt"]}, {"role": "user", "content": F.narration_message(words)}]
    window = None
    if fix and F.syntax_line(j.get("error") or "") and (jd / "scene.py").exists():
        # a syntax error: only the lines round it sent and written again
        messages, window = F.patch_message((jd / "scene.py").read_text(), j.get("error") or "")
    elif fix:
        messages += [{"role": "assistant", "content": (jd / "answer.md").read_text()},
                     {"role": "user", "content": F.FIX.format(error=j.get("error") or "")}]
    update(tid, lambda t: job_of(t, jid).update(status="writing", error=None, started=time.time()))
    try:
        text, usage, secs = F.chat(j["model"], messages)
    except Exception as e:  # noqa: BLE001
        update(tid, lambda t: job_of(t, jid).update(status="failed", stage="call", error=str(e)[:1500]))
        return
    att = {"kind": "fix" if fix else "write", "cost": usage.get("cost") or 0, "tokens_in": usage.get("prompt_tokens"),
           "tokens_out": usage.get("completion_tokens"), "seconds": round(secs, 1), "at": time.time(),
           "continued": usage.get("continued") or 0, **({"patch": list(window)} if window else {})}
    (jd / "attempts").mkdir(exist_ok=True)
    n = len(j["attempts"]) + 1
    (jd / "attempts" / f"{n}-answer.md").write_text(text)
    if window:
        code = F.apply_patch((jd / "scene.py").read_text(), text, window)
    else:
        (jd / "answer.md").write_text(text)
        code = F.code_of(text)
    (jd / "scene.py").write_text(code)
    (jd / "attempts" / f"{n}-scene.py").write_text(code)

    def put(t):
        jj = job_of(t, jid)
        jj["attempts"].append(att)
        jj.update(cost=round(sum(a["cost"] or 0 for a in jj["attempts"]), 6), lines=len(code.splitlines()),
                  fixed=jj.get("fixed") or fix, edited=False, repaired=None)
    update(tid, put)
    render_job(tid, jid)


def render_job(tid: str, jid: str, only: set[int] | None = None, force: bool = False) -> None:
    if load(tid).get("parts"):
        return render_parts(tid, jid, only, force)
    d = tdir(tid)
    jd = d / jid
    why, scene, mended = F.check_file(jd / "scene.py")
    if mended:
        update(tid, lambda t: job_of(t, jid).update(repaired=mended))
    if why:
        def bad(t):
            jj = job_of(t, jid)
            jj.update(status="failed", stage="check", error=why)
            _settle_first(jj, False)
        _auto_fix(update(tid, bad), tid, jid)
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
    t = update(tid, put)
    _auto_fix(t, tid, jid)


def _auto_fix(t: dict, tid: str, jid: str) -> None:
    """A single-pass job that failed at its check or render, never fixed nor edited: one fix call (auto_fix)."""
    j = job_of(t, jid)
    if (t.get("auto_fix", True) and tid not in _stop and j["status"] == "failed" and j.get("stage") in ("check", "render")
            and not any(a["kind"] == "fix" for a in j["attempts"]) and not j.get("edited") and j["attempts"]
            and not j.get("auto_fixed")):
        update(tid, lambda t: job_of(t, jid).update(auto_fixed=True))
        write(tid, jid, fix=True)


def _settle_first(j: dict, ok: bool) -> None:
    """Whether the model's one pass worked, settled once: by its first answer, before any fix or hand edit."""
    if "first_try" not in j and len(j["attempts"]) == 1 and not j.get("edited"):
        j["first_try"] = ok


def fix_once(tid: str, jid: str) -> None:
    t = load(tid)
    j = job_of(t, jid)
    if j["status"] in ("writing", "rendering", "queued"):
        raise RuntimeError("this job is still running")
    if t.get("parts") and j.get("parts") and not any(p.get("status") == "failed" for p in j["parts"]):
        raise RuntimeError("no part failed: nothing to fix (re-render it, or edit a part's code)")
    threading.Thread(target=write, args=(tid, jid, True), daemon=True).start()


def save_code(tid: str, jid: str, code: str, part: int | None = None) -> None:
    """A hand edit, rendered with no model call (said so on the job); in a test in parts, one part's code."""
    jd = tdir(tid) / jid
    jd.mkdir(exist_ok=True)
    if load(tid).get("parts"):
        if not part:
            raise ValueError("which part? (this test is made in parts)")
        pd = jd / "parts" / str(int(part))
        pd.mkdir(parents=True, exist_ok=True)
        (pd / "scene.py").write_text(code)

        def put(t):
            jj = job_of(t, jid)
            pp = jj["parts"][int(part) - 1]
            pp.update(lines=len(code.splitlines()), edited=True)
            jj.update(edited=True, lines=sum(x.get("lines") or 0 for x in jj["parts"]))
        update(tid, put)
        threading.Thread(target=render_job, args=(tid, jid, {int(part)}), daemon=True).start()
        return
    (jd / "scene.py").write_text(code)
    update(tid, lambda t: job_of(t, jid).update(edited=True, lines=len(code.splitlines())))
    threading.Thread(target=render_job, args=(tid, jid), daemon=True).start()


# ---------------------------------------------------------------- long videos, in parts ------------------------------

def _part_seconds(v) -> float:
    try:
        return max(0.0, min(600.0, float(v)))
    except (TypeError, ValueError):
        return F.PART_SECONDS


def _split(t: dict, words: dict) -> list[dict] | None:
    sec = (t.get("split") or {}).get("seconds")
    if sec is None or sec <= 0:
        return None
    return F.split(words, target=sec)


def _pdir(tid: str, jid: str, k: int) -> Path:
    return tdir(tid) / jid / "parts" / str(k)


def write_parts(tid: str, jid: str, fix: bool = False, only: list[int] | None = None) -> None:
    """Each part of the video written by its own call, all at once (`fix`: only the parts that failed, each one more
    call with its error), then the parts rendered and joined."""
    t = load(tid)
    d = tdir(tid)
    words = json.loads((d / "words.json").read_text())
    parts = t["parts"]
    j = job_of(t, jid)
    if fix and j.get("parts"):
        ks = [p["k"] for p in j["parts"] if p.get("status") == "failed" and (only is None or p["k"] in only)]
    else:
        ks = [p["k"] for p in parts]

    def start(t):
        jj = job_of(t, jid)
        if not fix or not jj.get("parts"):
            jj["parts"] = [{"k": p["k"], "start": p["start"], "end": p["end"], "status": "queued"} for p in parts]
        for k in ks:
            jj["parts"][k - 1].update(status="writing", error=None, stage=None)
        jj.update(status="writing", error=None, started=time.time())
    update(tid, start)
    threads = [threading.Thread(target=_write_part, args=(tid, jid, k, words, fix), daemon=True) for k in ks]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    if tid in _stop:
        return
    # the parts whose call came back (a failed call keeps its old code: not rendered again for it)
    done = {p["k"] for p in job_of(load(tid), jid)["parts"] if p["k"] in ks and p.get("status") == "written"}
    render_parts(tid, jid, done)


def _write_part(tid: str, jid: str, k: int, words: dict, fix: bool) -> None:
    try:
        _write_part_(tid, jid, k, words, fix)
    except Exception as e:  # noqa: BLE001 -- the part is marked failed, never left "writing"
        traceback.print_exc()
        update(tid, lambda t: job_of(t, jid)["parts"][k - 1].update(status="failed", stage="call", error=str(e)[:1500]))


def _write_part_(tid: str, jid: str, k: int, words: dict, fix: bool) -> None:
    t = load(tid)
    pd = _pdir(tid, jid, k)
    pd.mkdir(parents=True, exist_ok=True)
    j = job_of(t, jid)
    messages = [{"role": "system", "content": t["prompt"]},
                {"role": "user", "content": F.part_message(words, t["parts"], k)}]
    window = None
    err = j["parts"][k - 1].get("error") or ""
    if fix and F.syntax_line(err) and (pd / "scene.py").exists():
        messages, window = F.patch_message((pd / "scene.py").read_text(), err)
    elif fix:
        before = ((pd / "answer.md").read_text() if (pd / "answer.md").exists()
                  else "```python\n" + ((pd / "scene.py").read_text() if (pd / "scene.py").exists() else "") + "\n```")
        messages += [{"role": "assistant", "content": before},
                     {"role": "user", "content": F.FIX.format(error=j["parts"][k - 1].get("error") or "")}]
    try:
        text, usage, secs = F.chat(j["model"], messages)
    except Exception as e:  # noqa: BLE001
        update(tid, lambda t: job_of(t, jid)["parts"][k - 1].update(status="failed", stage="call", error=str(e)[:1500]))
        return
    code = F.apply_patch((pd / "scene.py").read_text(), text, window) if window else F.code_of(text)
    att = {"kind": "fix" if fix else "write", "part": k, "cost": usage.get("cost") or 0,
           "tokens_in": usage.get("prompt_tokens"), "tokens_out": usage.get("completion_tokens"),
           "seconds": round(secs, 1), "at": time.time(), "continued": usage.get("continued") or 0,
           **({"patch": list(window)} if window else {})}
    (jd := tdir(tid) / jid / "attempts").mkdir(parents=True, exist_ok=True)
    if not window:
        (pd / "answer.md").write_text(text)
    (pd / "scene.py").write_text(code)

    def put(t):
        jj = job_of(t, jid)
        jj["attempts"].append(att)
        n = len(jj["attempts"])
        pp = jj["parts"][k - 1]
        pp.update(status="written", lines=len(code.splitlines()), cost=round((pp.get("cost") or 0) + att["cost"], 6),
                  fixed=pp.get("fixed") or fix, edited=False, repaired=None)
        jj.update(cost=round(sum(a["cost"] or 0 for a in jj["attempts"]), 6), fixed=jj.get("fixed") or fix,
                  lines=sum(x.get("lines") or 0 for x in jj["parts"]))
        (jd / f"{n}-p{k}-answer.md").write_text(text)
        (jd / f"{n}-p{k}-scene.py").write_text(code)
    update(tid, put)


def render_parts(tid: str, jid: str, only: set[int] | None = None, force: bool = False) -> None:
    """Each part checked and rendered (V5_RENDER_JOBS at a time), made exactly its length, then all joined and the
    voice laid under them. A part already rendered from its code as it is now is kept, unless `force`."""
    t = load(tid)
    d, jd = tdir(tid), tdir(tid) / jid
    parts = t["parts"]
    j = job_of(t, jid)
    if not j.get("parts"):
        j["parts"] = [{"k": p["k"], "start": p["start"], "end": p["end"], "status": "queued"} for p in parts]
        update(tid, lambda t: job_of(t, jid).update(parts=j["parts"]))
    todo, ready = [], []
    for p in parts:
        k, pd = p["k"], _pdir(tid, jid, p["k"])
        out, code = pd / "part.mp4", pd / "scene.py"
        if not code.exists():
            continue
        fresh = out.exists() and out.stat().st_mtime >= code.stat().st_mtime
        failed = (j["parts"][k - 1].get("status") == "failed") if j.get("parts") else False
        # asked for, or its video missing or older than its code (a part that failed waits for its fix or an edit)
        if force or (only and k in only) or (not fresh and not failed):
            todo.append(k)
        elif fresh and not failed:
            ready.append(k)             # its video is there (made before a restart): it counts as done
    update(tid, lambda t: [job_of(t, jid)["parts"][k - 1].update(status="done", stage="done", error=None)
                           for k in ready if job_of(t, jid)["parts"][k - 1].get("status") != "done"])
    update(tid, lambda t: (job_of(t, jid).update(status="rendering", stage="render"),
                           [job_of(t, jid)["parts"][k - 1].update(status="rendering", error=None, stage="render")
                            for k in todo]))

    def one(k: int) -> None:
        p, pd = parts[k - 1], _pdir(tid, jid, k)
        (pd / "part.mp4").unlink(missing_ok=True)
        why, scene, mended = F.check_file(pd / "scene.py")
        if mended:
            update(tid, lambda t: job_of(t, jid)["parts"][k - 1].update(repaired=mended))
        if why:
            update(tid, lambda t: job_of(t, jid)["parts"][k - 1].update(status="failed", stage="check", error=why))
            return
        with _renders:
            if tid in _stop:
                return
            try:
                r = F.render_silent(pd, pd / "scene.py", scene, t["quality"], _procs.setdefault(tid, set()))
                if r["ok"]:
                    F.fit(r["silent"], p["end"] - p["start"], pd / "part.mp4")
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                r = {"ok": False, "seconds": 0, "error": str(e)[:1500]}

        def put(t):
            pp = job_of(t, jid)["parts"][k - 1]
            pp["render_seconds"] = r["seconds"]
            if r["ok"]:
                pp.update(status="done", stage="done", error=None, video_seconds=r["video_seconds"],
                          drift=round(r["video_seconds"] - (p["end"] - p["start"]), 2))
            else:
                pp.update(status="failed", stage="render", error=r["error"])
        update(tid, put)
    threads = [threading.Thread(target=one, args=(k,), daemon=True) for k in todo]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    if tid in _stop:
        update(tid, lambda t: job_of(t, jid).update(status="stopped", error="stopped"))
        return
    t = load(tid)
    j = job_of(t, jid)
    if any(p.get("status") in ("queued", "writing", "rendering") for p in j["parts"]):
        return                                  # another part is still being made: the last one settles the job
    bad = [p for p in j["parts"] if p.get("status") != "done" or not (_pdir(tid, jid, p["k"]) / "part.mp4").exists()]
    result: dict = {"render_seconds": round(sum(p.get("render_seconds") or 0 for p in j["parts"]), 1)}
    if bad:
        p = bad[0]
        what = f"part {p['k']} of {len(j['parts'])} ({p['start']:.1f}-{p['end']:.1f} s)"
        result.update(status="failed", stage=p.get("stage") or "render",
                      error=f"{what}: {p.get('error') or 'not written'}"
                      + (f"\n(and {len(bad) - 1} more part{'s' if len(bad) > 2 else ''} failed)" if len(bad) > 1 else ""))
    else:
        try:
            for old in ("video.mp4", "frames.jpg"):
                (jd / old).unlink(missing_ok=True)
            F.join([_pdir(tid, jid, p["k"]) / "part.mp4" for p in j["parts"]], jd / "silent.mp4")
            secs = F.finish(jd, jd / "silent.mp4", d / "voice.wav")
            result.update(status="done", stage="done", error=None, video_seconds=secs,
                          drift=round(sum(p.get("drift") or 0 for p in j["parts"]), 2))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            result.update(status="failed", stage="join", error=str(e)[:1500])

    def put(t):
        jj = job_of(t, jid)
        jj.update(result)
        # its one pass: every part's first answer rendered, none fixed or edited
        if "first_try" not in jj and all(a["kind"] == "write" for a in jj["attempts"]) and not jj.get("edited"):
            jj["first_try"] = result["status"] == "done"
    t = update(tid, put)
    # auto fix: each part that failed at its check or render and has had no fix (nor a hand edit) gets one
    if t.get("auto_fix", True) and tid not in _stop:
        again = [p["k"] for p in job_of(t, jid)["parts"] if p.get("status") == "failed"
                 and p.get("stage") in ("check", "render") and not p.get("fixed") and not p.get("edited")
                 and not p.get("auto_fixed")]
        if again:
            # marked first: a part gets one automatic fix, whatever comes of it
            update(tid, lambda t: [job_of(t, jid)["parts"][k - 1].update(auto_fixed=True) for k in again])
            write_parts(tid, jid, fix=True, only=again)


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


def restore() -> list[tuple[str, str]]:
    """At start: what a restart left half done. A call that was running is lost (its job, or its part, is marked
    failed: Fix once / Fix the failed parts calls again); a render that was running is started again from the code
    on disk (its (test, job) returned, for the server to resume)."""
    resume: list[tuple[str, str]] = []
    if not RUNS.exists():
        return resume
    lost = "the server restarted during this call"
    for f in RUNS.glob("*/test.json"):
        try:
            t = json.loads(f.read_text())
        except ValueError:
            continue
        changed = False
        for j in t["jobs"]:
            if j.get("parts"):
                busy = False
                for p in j["parts"]:
                    if p.get("status") in ("queued", "writing"):
                        p.update(status="failed", stage="call", error=lost)
                        changed = True
                    elif p.get("status") in ("rendering", "written"):
                        p.update(status="written", error=None)
                        busy = changed = True
                if busy:
                    j.update(status="rendering", stage="render", error=None)
                    resume.append((t["id"], j["id"]))
                elif j["status"] in ("queued", "writing", "rendering"):
                    j.update(status="failed", stage="call", error=lost)
                    changed = True
            elif j["status"] == "rendering" and (f.parent / j["id"] / "scene.py").exists():
                resume.append((t["id"], j["id"]))
            elif j["status"] in ("queued", "writing", "rendering"):
                j.update(status="failed", stage="call", error=lost)
                changed = True
        if t.get("voice", {}).get("status") == "running":
            t["voice"].update(status="failed", error="the server restarted")
            changed = True
        if changed:
            f.write_text(json.dumps(t, indent=1))
    return resume
