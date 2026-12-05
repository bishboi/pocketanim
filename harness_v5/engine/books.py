"""Books: a PDF uploaded, read, and scripted into short narrations, each of which can be built as a v5 test (every
model picked writing the whole video in one call), the way harness v3 makes videos from a book.

A book lives in harness_v5/books/<id>/: source.pdf, pages.json (each page's text), datalab.json and book.json (its
title, pages, sections, scripts and the script calls' cost). The steps:

    read     the PDF read by Datalab (harness_v3/engine/datalab.py; DATALAB_API_KEY): each page's text, and the
             sections from its headings (else every few pages). Datalab's result is cached by the PDF's hash.
    script   one model call (harness v3's script prompt): the pages chosen written as a few short videos, each a
             title and its narration, one spoken sentence a line. The narrations can be edited by hand.
    build    a video's narration made into a test (tests.create) with the models, voice and quality chosen.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

import freeform as F
import tests as T

sys.path.insert(1, str(T.V3 / "engine"))
import datalab  # noqa: E402  (harness v3's reader)
import langs  # noqa: E402
import prompts  # noqa: E402  (harness v3's script prompt and its parser)

BOOKS = T.ROOT / "books"
MAX_CHARS = 100000                       # the pages a script call reads (about 25k tokens)
_lock = threading.Lock()
_busy: set[str] = set()                  # books writing a script now


def script_model() -> str:
    return os.environ.get("V5_MODEL_SCRIPT") or os.environ.get("V3_MODEL_SCRIPT") or "openai/gpt-6-luna"


def bdir(bid: str) -> Path:
    if not re.fullmatch(r"[\w-]+", bid or ""):
        raise ValueError("bad book id")
    return BOOKS / bid


def load(bid: str) -> dict:
    p = bdir(bid) / "book.json"
    if not p.exists():
        raise FileNotFoundError(bid)
    return json.loads(p.read_text())


def _save(book: dict) -> None:
    book["cost"] = round(sum(s.get("cost") or 0 for s in book["scripts"]) + ((book.get("read") or {}).get("cost") or 0), 6)
    p = bdir(book["id"]) / "book.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(book, indent=1))
    tmp.replace(p)


def _update(bid: str, fn) -> dict:
    with _lock:
        b = load(bid)
        fn(b)
        _save(b)
        return b


def pages(bid: str) -> list[str]:
    p = bdir(bid) / "pages.json"
    return json.loads(p.read_text()) if p.exists() else []


def pages_text(bid: str, a: int, b: int, limit: int = MAX_CHARS) -> str:
    texts = pages(bid)
    a, b = max(1, a), min(len(texts), b)
    return "\n\n".join(f"[page {k}]\n{texts[k - 1]}" for k in range(a, b + 1))[:limit]


def listing() -> list[dict]:
    out = []
    for p in sorted(BOOKS.glob("*/book.json"), reverse=True):
        try:
            b = json.loads(p.read_text())
        except ValueError:
            continue
        out.append({k: b.get(k) for k in ("id", "title", "created", "pages", "status", "cost")}
                   | {"scripts": len(b["scripts"]), "videos": sum(len(s.get("videos") or []) for s in b["scripts"]),
                      "built": sum(1 for s in b["scripts"] for v in s.get("videos") or [] if v.get("test"))})
    return out


# ---------------------------------------------------------------- read ------------------------------------------------

def add(name: str, data: bytes) -> dict:
    """The PDF kept, and read by Datalab in a thread (the book is "reading" till then)."""
    if not data.startswith(b"%PDF"):
        raise ValueError("that is not a PDF")
    if not os.environ.get("DATALAB_API_KEY", "").strip():
        raise ValueError("no DATALAB_API_KEY: the PDF is read by Datalab (put the key in harness_v5/.env.local)")
    bid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    d = bdir(bid)
    d.mkdir(parents=True)
    (d / "source.pdf").write_bytes(data)
    title = re.sub(r"\.pdf$", "", name or "", flags=re.I).replace("_", " ").strip() or "Untitled"
    book = {"id": bid, "title": title, "name": name, "created": time.time(), "pages": 0, "status": "reading",
            "sections": [], "scripts": [], "cost": 0.0, "read": {"status": "running", "started": time.time()}}
    with _lock:
        _save(book)
    threading.Thread(target=_read, args=(bid,), daemon=True).start()
    return book


def reread(bid: str) -> None:
    def go(b):
        if b["status"] == "reading":
            raise RuntimeError("the PDF is being read: wait for it")
        b.update(status="reading", read={"status": "running", "started": time.time()})
    _update(bid, go)
    threading.Thread(target=_read, args=(bid,), daemon=True).start()


def _read(bid: str) -> None:
    d = bdir(bid)
    try:
        result, cached = datalab.convert((d / "source.pdf").read_bytes())
        (d / "datalab.json").write_text(json.dumps(result.get("json")))
        texts, heads, title = datalab.pages_and_heads(result["json"])
        (d / "pages.json").write_text(json.dumps(texts))
        sections = _sections(heads, len(texts))
        cents = (result.get("cost_breakdown") or {}).get("final_cost_cents")

        def done(b):
            if title and b["title"] == re.sub(r"\.pdf$", "", b["name"] or "", flags=re.I).replace("_", " ").strip():
                b["title"] = title[:120]
            b.update(pages=len(texts), sections=sections, status="done")
            b["read"].update(status="done", cached=cached, chars=sum(len(t) for t in texts),
                             cost=0.0 if cached or cents is None else round(cents / 100, 4),
                             seconds=round(time.time() - b["read"]["started"], 1),
                             from_headings=bool(heads))
        _update(bid, done)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        _update(bid, lambda b: (b.update(status="failed"),
                                b["read"].update(status="failed", error=str(e)[:1500],
                                                 seconds=round(time.time() - b["read"]["started"], 1))))


def _sections(heads: list[dict], n: int) -> list[dict]:
    """Its sections from its headings' top two levels (each running to where the next starts); every few pages when
    it has none."""
    if heads:
        top = min(h["level"] for h in heads)
        heads = [h for h in heads if h["level"] <= top + 1]
        out = []
        for k, h in enumerate(heads):
            nxt = next((x["page"] for x in heads[k + 1:] if x["level"] <= h["level"]), n)
            out.append({"title": h["title"], "level": h["level"] - top, "from": h["page"], "to": max(h["page"], nxt)})
        return out
    step = 4 if n > 8 else max(1, n)
    return [{"title": f"Pages {a}-{min(n, a + step - 1)}", "level": 0, "from": a, "to": min(n, a + step - 1)}
            for a in range(1, n + 1, step)]


# ---------------------------------------------------------------- script ----------------------------------------------

def script(bid: str, body: dict) -> str:
    """Start a script of pages from-to (one call, in a thread); its id."""
    with _lock:
        if bid in _busy:
            raise RuntimeError("this book is writing a script: wait for it")
        b = load(bid)
        if b["status"] != "done":
            raise RuntimeError("the PDF is not read yet")
        a, z = max(1, int(body.get("from") or 1)), min(b["pages"], int(body.get("to") or b["pages"]))
        if a > z:
            raise ValueError("the pages are empty")
        sid = uuid.uuid4().hex[:6]
        mode = body.get("mode") if body.get("mode") in ("series", "long", "quick") else (
            "long" if body.get("long") else "series")
        sec = next((s["title"] for s in b["sections"] if s["from"] == a and s["to"] == z), "")
        b["scripts"].append({
            "id": sid, "from": a, "to": z, "title": sec or f"Pages {a}-{z}", "status": "running", "started": time.time(),
            "settings": {"model": str(body.get("model") or "").strip() or script_model(),
                         # series (the default): the videos planned, then each written by its own call to its
                         # length; long: one video in chapters; quick: a few short videos in one call
                         "mode": mode,
                         "long": mode == "long",
                         "minutes": max(1.0, min(30.0, float(body.get("minutes") or (8 if mode == "long" else 4)))),
                         # 0: as many videos as the pages need
                         "videos": 1 if mode == "long" else max(0, min(12, int(body.get("videos") or 0)))
                         if mode == "series" else max(1, min(12, int(body.get("videos") or 3))),
                         "seconds": max(15, min(600, int(body.get("seconds") or 120))),
                         "notes": str(body.get("notes") or "")[:2000],
                         "language": body.get("language") if body.get("language") in langs.LANGS else "en"},
            "videos": []})
        _save(b)
        _busy.add(bid)
    threading.Thread(target=_script, args=(bid, sid), daemon=True).start()
    return sid


def _script(bid: str, sid: str) -> None:
    sc = next(s for s in load(bid)["scripts"] if s["id"] == sid)
    st = sc["settings"]
    out: dict = {}
    try:
        if st.get("mode", "long" if st.get("long") else "quick") in ("long", "series"):
            out.update(_long(bid, sc) if st.get("long") else _series(bid, sc))
            out["status"] = "done"
            return
        system, user = prompts.script_prompt(pages_text(bid, sc["from"], sc["to"]), st["videos"], st["seconds"],
                                             st["notes"], st["language"])
        text, usage, secs = F.chat(st["model"], [{"role": "system", "content": system}, {"role": "user", "content": user}])
        (bdir(bid) / f"script-{sid}.md").write_text(text)
        out.update(cost=usage.get("cost") or 0, tokens_in=usage.get("prompt_tokens"),
                   tokens_out=usage.get("completion_tokens"), call_seconds=round(secs, 1))
        videos = prompts.parse_script(text)
        if not videos:
            raise RuntimeError("the answer had no `VIDEO:` parts: " + text[:300])
        out.update(status="done", videos=[v | {"test": None, "tests": []} for v in videos])
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        out.update(status="failed", error=str(e)[:1500])
    finally:
        out["seconds"] = round(time.time() - sc["started"], 1)

        def put(b):
            s = next((s for s in b["scripts"] if s["id"] == sid), None)
            if s is not None:
                s.update(out)
        try:
            _update(bid, put)
        finally:
            _busy.discard(bid)


# ---------------------------------------------------------------- a series of videos ---------------------------------

WORDS_A_MINUTE = float(os.environ.get("V5_WORDS_A_MINUTE", "135"))   # the voice's pace, pauses between lines included

SERIES_PLAN = """You are a great teacher planning a SERIES of animated explainer videos (in the style of Vox,
Kurzgesagt, TED-Ed) from pages of a book. Each video is about @MIN@ minutes long and stands on its own, and together
they cover what the pages teach, in the book's order. Plan them; write only this, nothing else:

SERIES: the series' title
VIDEO: a short title | what it tells, from the pages (3-6 sentences: its question, the events, people, numbers and
ideas it covers, in order, and the answer it ends on) | MINUTES

@COUNT@. MINUTES is its length (e.g. 4.5), about @MIN@. Give each video one clear question and enough of the pages to
fill its minutes with real content: their examples, people, numbers, causes and consequences, the wrong ideas people
had. Facts come from the pages only: no invented events, people, quotes, numbers or dates; when the pages hold less
than the videos need, plan fewer or shorter videos rather than pad."""

SERIES_VIDEO = """You write the narration of ONE animated explainer video (Vox, Kurzgesagt, TED-Ed), part of a series
made from pages of a book. Write only its spoken lines, one sentence a line, about WORDS words (it is spoken in about
MIN minutes: that length matters, use the pages' depth to fill it, never padding), nothing else: no title, no notes.
SECTIONS
""" + prompts.SCRIPT.split("HOW A GREAT TEACHER TELLS IT:", 1)[1].replace(
    "\n- One story with one big question, asked in the first video and answered by the last. Each video picks up where the\n"
    "  one before leaves off and ends on something open that the next one answers (the last ends on the answer).", "") + """
- It stands on its own: open with a hook (a scene, a puzzle, a surprising number) and its question in the first
  lines, answer it by the end, and end on one line that opens the next video's question (the last video: on a line
  that looks back over the series).
- Never tell what another video of the series tells (their plans are below); a one-line reminder is enough."""

SECTIONS = """Mark its 2-5 sections with a line `# Section title` before each (not spoken: they help the animation;
the first one before the first line)."""

EXPAND = """That narration is WORDS_NOW words; it must be about WORDS words (MIN minutes). Write the whole narration again
at full length: keep what works, and go deeper with what the pages hold (another example, a number made tangible, a
cause or consequence, a wrong idea and why it fails, a moment told as a scene). Only the spoken lines (and `# Section`
lines), one sentence a line, nothing else."""


def _parse_series(text: str) -> tuple[str, list[dict]]:
    title, out = "", []
    for line in text.splitlines():
        s = line.strip().strip("*").strip()
        low = s.lower()
        if low.startswith("series:"):
            title = s.split(":", 1)[1].strip(" *#")
        elif low.startswith("video"):
            body = s.split(":", 1)[1] if ":" in s else s[5:]
            parts = [p.strip() for p in body.split("|")]
            if not parts or not parts[0]:
                continue
            m = re.search(r"\d+(?:\.\d+)?", parts[-1]) if len(parts) > 2 else None
            out.append({"title": parts[0].strip(" *#"), "plan": parts[1] if len(parts) > 1 else "",
                        "minutes": max(0.5, min(30.0, float(m.group(0)))) if m else None})
    return title, out


def words_of(narration: str) -> int:
    """The spoken words (a `# Section` line is not spoken)."""
    return sum(len(ln.split()) for ln in narration.splitlines() if ln.strip() and not ln.lstrip().startswith("#"))


def _clean(out: str) -> list[str]:
    lines = []
    for ln in out.splitlines():
        s = ln.strip()
        if not s or s.startswith("```") or s.lower().startswith(("title:", "video:")):
            continue
        if s.startswith("#"):
            t = s.lstrip("#").strip(" *")
            if t:
                lines.append(f"# {t}")
            continue
        lines.append(s if s.startswith(("@", "{")) else re.sub(r"^[\s*\-•>\d.)]*", "", s).strip())
    return [ln for ln in lines if ln]


def _series(bid: str, sc: dict) -> dict:
    """Several videos, each long enough to tell its part well: the series planned in one call, then each video
    written by its own call (all at once) to its length in words, told what the others cover; a video that comes
    back under 80% of its length is written again at full length (one more call)."""
    from concurrent.futures import ThreadPoolExecutor
    st = sc["settings"]
    pages_ = pages_text(bid, sc["from"], sc["to"])
    lang = prompts.SCRIPT_LANG.get(st["language"] or "en", "")
    calls: list[dict] = []
    lock = threading.Lock()

    def call(messages: list[dict], what: str) -> str:
        text, usage, secs = F.chat(st["model"], messages)
        with lock:
            calls.append({"what": what, "cost": usage.get("cost") or 0, "tokens_in": usage.get("prompt_tokens") or 0,
                          "tokens_out": usage.get("completion_tokens") or 0, "seconds": round(secs, 1)})
        return text
    mins = st["minutes"]
    count = (f"Plan exactly {st['videos']} video{'s' if st['videos'] != 1 else ''}" if st["videos"] else
             f"Plan as many videos as the pages need (each about {mins:g} minutes; at most 12)")
    system = SERIES_PLAN.replace("@MIN@", f"{mins:g}").replace("@COUNT@", count) + lang
    user = (f"THE TEACHER'S NOTES: {st['notes']}\n" if st["notes"].strip() else "") + f"THE PAGES:\n{pages_}"
    plan = call([{"role": "system", "content": system}, {"role": "user", "content": user}], "the plan")
    (bdir(bid) / f"script-{sc['id']}-plan.md").write_text(plan)
    title, videos = _parse_series(plan)
    if not videos:
        raise RuntimeError("the plan had no `VIDEO:` lines: " + plan[:300])
    videos = videos[:12]
    for v in videos:
        v["minutes"] = v["minutes"] or mins

    def write(k: int) -> dict:
        v = videos[k]
        words = int(v["minutes"] * WORDS_A_MINUTE)
        system = (SERIES_VIDEO.replace("WORDS", str(words)).replace("MIN", f"{v['minutes']:g}")
                  .replace("SECTIONS", SECTIONS if v["minutes"] >= 2.5 else "") + lang)
        plan_ = "\n".join(f"{'>> ' if i == k else '   '}{i + 1}. {x['title']}: {x['plan']} ({x['minutes']:g} min)"
                           for i, x in enumerate(videos))
        user = (f"THE SERIES: {title}\nITS VIDEOS (>> is the one you write):\n{plan_}\n"
                + (f"THE TEACHER'S NOTES: {st['notes']}\n" if st["notes"].strip() else "")
                + f"\nWrite video {k + 1}, \"{v['title']}\": about {words} words, one sentence a line."
                + f"\n\nTHE PAGES:\n{pages_}")
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        out = call(msgs, f"video {k + 1}")
        lines = _clean(out)
        n = words_of("\n".join(lines))
        expanded = False
        if n < 0.8 * words:                     # too short: written again at full length (once)
            more = call(msgs + [{"role": "assistant", "content": out},
                                {"role": "user", "content": EXPAND.replace("WORDS_NOW", str(n)).replace(
                                    "WORDS", str(words)).replace("MIN", f"{v['minutes']:g}")}], f"video {k + 1}: longer")
            longer = _clean(more)
            if words_of("\n".join(longer)) > n:
                lines, expanded = longer, True
        narration = "\n".join(lines)
        return {"title": v["title"], "plan": v["plan"], "minutes": v["minutes"], "target_words": words,
                "words": words_of(narration), "expanded": expanded, "narration": narration, "test": None, "tests": []}
    with ThreadPoolExecutor(max_workers=min(8, len(videos))) as pool:
        made = list(pool.map(write, range(len(videos))))
    (bdir(bid) / f"script-{sc['id']}.md").write_text(
        "\n\n".join(f"VIDEO: {v['title']}\n{v['narration']}" for v in made))
    return {"videos": made, "series": title, "calls": calls, "cost": round(sum(c["cost"] for c in calls), 6),
            "tokens_in": sum(c["tokens_in"] for c in calls), "tokens_out": sum(c["tokens_out"] for c in calls),
            "call_seconds": round(sum(c["seconds"] for c in calls), 1)}


def _long(bid: str, sc: dict) -> dict:
    """One long video in two steps (one call writes far less than it is asked for): its chapters planned, then every
    chapter written by its own call, all at once, each told its length and what comes either side. The narration
    marks each chapter (`# Title`: not spoken; the scene writer sees where chapters start)."""
    from concurrent.futures import ThreadPoolExecutor
    st = sc["settings"]
    pages_ = pages_text(bid, sc["from"], sc["to"])
    calls: list[dict] = []
    lock = threading.Lock()

    def call(system: str, user: str, what: str) -> str:
        text, usage, secs = F.chat(st["model"], [{"role": "system", "content": system}, {"role": "user", "content": user}])
        with lock:
            calls.append({"what": what, "cost": usage.get("cost") or 0, "tokens_in": usage.get("prompt_tokens") or 0,
                          "tokens_out": usage.get("completion_tokens") or 0, "seconds": round(secs, 1)})
        return text
    system, user = prompts.outline_prompt(pages_, st["notes"], st["language"], st["minutes"])
    plan = call(system, user, "the chapters")
    (bdir(bid) / f"script-{sc['id']}-plan.md").write_text(plan)
    title, chapters = prompts.parse_outline(plan)
    if not chapters:
        raise RuntimeError("the plan had no `CHAPTER:` lines: " + plan[:300])

    def write(k: int) -> list[str]:
        system, user = prompts.chapter_prompt(pages_, title, chapters, k, st["notes"], st["language"])
        out = call(system, user, f"chapter {k + 1}")
        # list marks a model adds taken off; a character's `@name:` and a `{cue}` kept
        lines = [ln.strip() if ln.lstrip().startswith(("@", "{")) else re.sub(r"^[\s*\-•>#\d.)]*", "", ln).strip()
                 for ln in out.splitlines()]
        return [ln for ln in lines if ln and not ln.lower().startswith(("chapter", "title:", "```"))]
    with ThreadPoolExecutor(max_workers=min(8, len(chapters))) as pool:
        parts = list(pool.map(write, range(len(chapters))))
    narration = "\n".join(f"# {c['title']}\n" + "\n".join(p) for c, p in zip(chapters, parts))
    (bdir(bid) / f"script-{sc['id']}.md").write_text(narration)
    return {"videos": [{"title": title or sc["title"], "narration": narration, "test": None, "tests": []}],
            "chapters": [{**c, "words": len(" ".join(p).split())} for c, p in zip(chapters, parts)],
            "calls": calls, "cost": round(sum(c["cost"] for c in calls), 6),
            "tokens_in": sum(c["tokens_in"] for c in calls), "tokens_out": sum(c["tokens_out"] for c in calls),
            "call_seconds": round(max(c["seconds"] for c in calls), 1)}


def set_video(bid: str, sid: str, k: int, title: str, narration: str) -> None:
    def go(b):
        v = next(s for s in b["scripts"] if s["id"] == sid)["videos"][k]
        v.update(title=title.strip() or v["title"], narration=narration.strip() or v["narration"])
        v["words"] = words_of(v["narration"])
    _update(bid, go)


def delete_script(bid: str, sid: str) -> None:
    _update(bid, lambda b: b.update(scripts=[s for s in b["scripts"] if s["id"] != sid]))


def delete(bid: str) -> None:
    import shutil
    if bid in _busy:
        raise RuntimeError("this book is writing a script: wait for it")
    shutil.rmtree(bdir(bid), ignore_errors=True)


# ---------------------------------------------------------------- build -----------------------------------------------

def build(bid: str, sid: str, which: int | None, body: dict) -> list[str]:
    """Video `which` of the script (every video not built yet, when None) made into tests; their ids."""
    b = load(bid)
    sc = next(s for s in b["scripts"] if s["id"] == sid)
    ks = [which] if which is not None else [k for k, v in enumerate(sc["videos"]) if not v.get("test")]
    made = []
    for k in ks:
        v = sc["videos"][k]
        t = T.create({"title": f"{b['title']} · {v['title']}", "narration": v["narration"],
                      "models": body.get("models") or [], "voice": body.get("voice"), "quality": body.get("quality"),
                      "prompt": body.get("prompt") or "", "language": sc["settings"].get("language") or "en",
                      "part_seconds": body.get("part_seconds"), "auto_fix": body.get("auto_fix")})
        T.update(t["id"], lambda x: x.update(book={"id": bid, "title": b["title"], "script": sid, "video": k,
                                                   "pages": f"{sc['from']}-{sc['to']}"}))
        made.append((k, t["id"]))

    def put(b):
        s = next(s for s in b["scripts"] if s["id"] == sid)
        for k, tid in made:
            s["videos"][k]["test"] = tid
            s["videos"][k].setdefault("tests", []).append(tid)
    _update(bid, put)
    return [tid for _, tid in made]


def view(bid: str) -> dict:
    """The book with each video's test (status, cost, how many models rendered) beside it."""
    b = load(bid)
    for sc in b["scripts"]:
        for v in sc.get("videos") or []:
            if v.get("test"):
                try:
                    t = T.load(v["test"])
                    v["test_info"] = {"status": T.status(t), "models": len(t["jobs"]),
                                      "rendered": sum(1 for j in t["jobs"] if j["status"] == "done"),
                                      "cost": round(sum(j.get("cost") or 0 for j in t["jobs"]), 4)}
                except FileNotFoundError:
                    v["test_info"] = None
    return {"book": b, "busy": bid in _busy}


def restore() -> None:
    """At start: a read or a script the server stopped in the middle of is marked failed (do it again)."""
    for p in BOOKS.glob("*/book.json"):
        try:
            b = json.loads(p.read_text())
        except ValueError:
            continue
        hit = False
        if b.get("status") == "reading":
            b["status"] = "failed"
            b["read"].update(status="failed", error="the server stopped while it was reading: read it again")
            hit = True
        for s in b["scripts"]:
            if s.get("status") == "running":
                s.update(status="failed", error="the server stopped while it was writing: write it again")
                hit = True
        if hit:
            with _lock:
                _save(b)
