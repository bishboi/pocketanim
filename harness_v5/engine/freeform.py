"""Free-form Manim in one pass: a model is given the narration (each line with its time on the voice track) and writes
one complete Manim scene in ONE call; it is checked (only what may not run here is refused), rendered exactly as
written, and the voice laid under it. Nothing mends it unless asked: `fix_once` is one more call with the error, and
a hand edit is rendered with no call at all.

The code is the model's own Python, run in its own process with a time limit (V5_RENDER_TIMEOUT). The check below
refuses imports other than manim/numpy/math/random and names that reach files, processes or the network; it is a
guard, not a sandbox.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PYTHON = os.environ.get("V5_PYTHON") or str(REPO / ".venv3" / "bin" / "python")
RENDER_TIMEOUT = int(os.environ.get("V5_RENDER_TIMEOUT", "1200"))
MAX_TOKENS = int(os.environ.get("V5_MAX_TOKENS", "32000"))

PROMPT = """You are an expert Manim Community Edition animator (manim v0.19+, Python 3.11) making a short educational
explainer video in the style of a modern YouTube explainer (Vox, Kurzgesagt, TED-Ed): clear, warm, purposeful motion,
every idea shown, not just written.

You are given the narration line by line, each with the second it starts and ends on the voice track. Write ONE
complete Python file with one class `Explainer(Scene)` whose animation plays in sync with the voice:
- what a line talks about appears and moves while that line is spoken (start each line's animations at its start
  time; use self.wait() to fill to the next line; keep a running clock so you never drift);
- the whole scene lasts exactly the total duration given (end with a wait to reach it);
- show the ideas with shapes, simple drawn objects (built from Manim primitives), diagrams, real maps (below), arrows,
  numbers that count, motion; short on-screen words only (titles, labels of 1-4 words): the voice says the rest;
- keep everything inside the frame (x from -7 to 7, y from -4 to 4) with margins, nothing overlapping by accident,
  text large enough to read on a phone (font_size 28 or more); remove or transform what is done before adding more;
- the look: background "#EFE4C8" (cream paper), ink "#1D1C1A", accent "#F7C514" (yellow), also "#D35836" (coral),
  "#2E7D74" (teal), "#2F3B4C" (navy), "#5B8C3A" (green), "#8DB3C7" (sky); bold sans font for titles.

THE CODE: it must run first time, so write it plainly. Build it from small helper methods (one per beat or
recurring object, each 10-60 lines) that construct() calls in order; keep each statement short (one call or one
small list a line; no huge nested expressions, no long lambdas); close every bracket on the line or block it opens;
no code fences or prose inside the file. Reuse helpers instead of repeating near-identical code: a tight file of a few
hundred lines is better than a long one.

MAPS: never draw a country, coast, continent, island or any map by hand: its shape would be wrong. Every map comes
from realmap (real borders from Natural Earth; for the past, the states as they stood in a year):
    from realmap import Map
    m = Map("india")              # a country, or a region: world, europe, mediterranean, middle east, africa, south
                                  # asia, east asia, southeast asia, silk road, indian ocean, americas, ... or
                                  # "LON0,LAT0,LON1,LAT1"; 12 x 6.6 units by default (width=, height=); centred
    m = Map("europe", year=1500)  # the states of that time (nearest map of 2000 BC .. 2010); names=True labels the
                                  # biggest; rivers=True draws the rivers; provinces=True a country's states
    m["France"]                   # a country (with a year: a state of that time) that is part of the map: animate it
                                  # (m["France"].animate.set_fill(CORAL, 0.8)); an unknown name raises an error
    m.highlight("Bengal", color=CORAL, opacity=0.7)   # a new shaded shape on top: a country, state (a modern name is
                                  # found in the map's year too), province, or sea
    m.outline("Gujarat", color=TEAL, width=5)
    m.pin("Calicut", label="Calicut", color=CORAL)    # a dot at the real place and its name (label=False: none)
    m.route(["Lisbon", (18.4, -34.4), "Calicut"], color=CORAL, width=5, arc=0.1)   # a line through real places
                                  # (names or (lon, lat) waypoints, to keep a sea route off land): Create it or move
                                  # a ship along it (MoveAlongPath)
    m.river("Ganges"), m.label("Arabian Sea", at=(65, 15)), m.at("Delhi")   # a river; words on a place; its point
  A place beyond the map's window is put on its edge, on its way there. Marks are made where the map stands when they
  are made: place and scale the map first (m.scale(0.8).to_edge(LEFT)), then make its marks, and group them with it
  (VGroup(m, pin)) to move them together. Zoom by making a closer Map and cross-fading to it.

Constraints: import only from manim, numpy, math, random and realmap. No external files, no images, no SVGs, no sound calls,
no LaTeX (Tex, MathTex and DecimalNumber's LaTeX are not installed: use Text, and Integer/DecimalNumber only via
Text you update yourself). The camera is the default Scene camera (no MovingCameraScene). Answer with only the code
in one ```python block."""

FIX = """The scene you wrote did not render. Here is the error (the end of Manim's output):

{error}

Answer with the whole corrected file, in one ```python block, keeping everything else as it was."""

ALLOWED = {"manim", "numpy", "math", "random", "realmap"}
# attributes that reach past what a drawing needs (realmap's data module, the interpreter's)
BANNED_ATTRS = {"os", "sys", "subprocess", "system", "popen", "builtins", "importlib", "_geo", "geo"}
# A hand-drawn map: a shape of many typed-in points whose name says it is a place (realmap draws real ones).
MAP_WORDS = re.compile(r"(map|coast|shore|continent|countr|border|island|peninsula|outline_of|landmass|europe|asia|"
                       r"africa|america|india|china|japan|britain|england|france|italy|spain|germany|russia|arabia|"
                       r"persia|egypt|iberia|balkan|anatolia|bengal|gujarat|punjab|deccan|ceylon|sri_?lanka|"
                       r"australia|ocean|mediterran|nile|ganges|indus|empire|kingdom)", re.I)
MAP_POINTS = 12
BANNED = {"open", "exec", "eval", "compile", "__import__", "subprocess", "os", "sys", "shutil", "socket", "requests",
          "urllib", "pathlib", "globals", "locals", "getattr", "setattr", "delattr", "input", "breakpoint"}


def chapters_at(words: dict) -> dict[int, str]:
    """{line index: chapter title} where a chapter starts (a `# Title` line in the narration)."""
    return {w["line"]: w["chapter"] for w in words.get("words") or [] if w.get("chapter")}


def narration_lines(words: dict, a: int = 0, b: int | None = None, offset: float = 0.0, mark: tuple | None = None) -> str:
    """Lines a..b as `start-end  text` (times less `offset`), a chapter's title before its first line; `mark`
    (i, j): those lines marked `>>` (the part being written)."""
    ch = chapters_at(words)
    out = []
    for i, l in enumerate(words["lines"][a:b], start=a):
        if i in ch:
            out.append(f"== CHAPTER: {ch[i]} ==")
        m = ">> " if mark and mark[0] <= i < mark[1] else ("   " if mark else "")
        out.append(f"{m}{l['start'] - offset:7.2f}-{l['end'] - offset:7.2f}  {l['text']}")
    return "\n".join(out)


# ---------------------------------------------------------------- long videos, in parts ------------------------------

PART_SECONDS = float(os.environ.get("V5_PART_SECONDS", "180"))    # a part's length, about
SPLIT_AT = float(os.environ.get("V5_SPLIT_AT", "1.25"))           # parts only for a voice over 1.25 x a part

PART = """THIS VIDEO IS LONG, SO IT IS MADE IN {n} PARTS, each written by itself (in other calls) and joined end to end.
You write PART {k} OF {n} ONLY: the lines marked >> below, from {a:.2f} s to {b:.2f} s of the video.
- Your scene's own clock starts at 0 = {a:.2f} s of the video and it lasts exactly {d:.2f} seconds; the times under
  YOUR PART are on your clock (its lines start at those times; end with a wait to reach {d:.2f} s).
- {start}
- {end}
- Keep the look of the whole video: the palette, fonts and style above; a thing other parts show too (a map, a
  character, a machine) is drawn the same way: a map is the same realmap Map.

THE WHOLE NARRATION (for context; seconds on the whole video; >> = your part):
{whole}

YOUR PART ({d:.2f} seconds; start-end seconds on YOUR clock, line):
{mine}"""


def split(words: dict, target: float = PART_SECONDS, at: float = SPLIT_AT) -> list[dict] | None:
    """The voice cut into the fewest parts of about `target` seconds or less, cut at even times, each cut moved to
    the nearest gap between lines (to a chapter's start where one is near): [{k, from, to (line indices), start, end
    (seconds)}]; None when the voice is under `at` x `target` (one pass)."""
    import math
    lines, total = words["lines"], float(words["seconds"])
    if target <= 0 or total <= target * at or len(lines) < 4:
        return None
    n = max(2, math.ceil(total / target))
    ch = set(chapters_at(words))
    span = total / n
    cuts: list[int] = []
    for i in range(1, n):
        ideal = i * span
        lo = cuts[-1] + 1 if cuts else 1
        options = list(range(lo, len(lines) - (n - 1 - i)))
        if not options:
            break
        near_ch = [j for j in options if j in ch and abs(lines[j]["start"] - ideal) <= span * 0.25]
        pool = near_ch or options
        cuts.append(min(pool, key=lambda j: abs(lines[j]["start"] - ideal)))
    bounds = [0] + cuts + [len(lines)]
    times = [0.0] + [round((lines[j - 1]["end"] + lines[j]["start"]) / 2, 3) for j in cuts] + [total]
    return [{"k": k + 1, "from": bounds[k], "to": bounds[k + 1], "start": times[k], "end": times[k + 1]}
            for k in range(len(bounds) - 1)]


def part_message(words: dict, parts: list[dict], k: int) -> str:
    p = parts[k - 1]
    n = len(parts)
    start = ("It opens the video." if k == 1 else
             "It starts on a clean screen just after the part before ends: bring your first things in within its "
             "first second (a chapter's title card where a chapter starts).")
    end = ("It ends the video." if k == n else
           "End it by fading everything out in its last 0.5 s: the next part starts on a clean screen.")
    return (f"TOTAL DURATION of the whole video: {words['seconds']:.2f} seconds\n"
            + PART.format(n=n, k=k, a=p["start"], b=p["end"], d=p["end"] - p["start"], start=start, end=end,
                          whole=narration_lines(words, mark=(p["from"], p["to"])),
                          mine=narration_lines(words, p["from"], p["to"], offset=p["start"])))


def narration_message(words: dict) -> str:
    return (f"TOTAL DURATION: {words['seconds']:.2f} seconds\nNARRATION (start-end seconds, line):\n"
            + narration_lines(words))


CONTINUES = int(os.environ.get("V5_CONTINUES", "3"))
CONTINUE = ("Your answer was cut off at the length limit. Continue it from the exact character where it stopped: no "
            "repetition, no preamble, no new code fence; close the ```python block when the file is done.")


def _call(model: str, messages: list[dict], key: str) -> dict:
    body = {"model": model, "messages": messages, "max_tokens": MAX_TOKENS, "usage": {"include": True}}
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "X-Title": "pocketanim harness v5"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"OpenRouter said {e.code}: {e.read().decode(errors='replace')[:400]}") from e
    if "choices" not in out:
        raise RuntimeError(f"no answer: {json.dumps(out)[:400]}")
    return out


def chat(model: str, messages: list[dict]) -> tuple[str, dict, float]:
    """One OpenRouter call: (its text, its usage with cost, seconds). An answer cut off at the length limit is
    continued (up to V5_CONTINUES more calls, counted in its usage as `continued`), so a long scene is not lost."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("no OPENROUTER_API_KEY: put it in harness_v5/.env.local")
    t = time.time()
    text, usage = "", {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "continued": 0}
    convo = list(messages)
    for k in range(CONTINUES + 1):
        out = _call(model, convo, key)
        ch = out["choices"][0]
        part = ch["message"].get("content") or ""
        u = out.get("usage") or {}
        for f in ("cost", "prompt_tokens", "completion_tokens"):
            usage[f] += u.get(f) or 0
        text += part
        if ch.get("finish_reason") not in ("length", "max_tokens") or not part.strip() or k == CONTINUES:
            break
        usage["continued"] += 1
        convo = list(messages) + [{"role": "assistant", "content": text}, {"role": "user", "content": CONTINUE}]
    return text, usage, time.time() - t


def code_of(text: str) -> str:
    """The code in an answer: its (longest) ```python block, else the whole answer."""
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len)
    m = re.search(r"```(?:python|py)?\s*\n(.*)$", text, re.S)          # an unclosed block (the answer cut off)
    return m.group(1) if m else text


# ---------------------------------------------------------------- syntax errors --------------------------------------

def _parse_error(code: str):
    try:
        ast.parse(code)
        return None
    except SyntaxError as e:
        return e


def repair(code: str, tries: int = 6) -> tuple[str | None, list[str]]:
    """A syntax slip mended with no model call: the few one-character edits a slip usually needs (a stray or missing
    bracket, a missing comma or colon, a fence line left in), each kept only if the file then parses (or its first
    error moves on). (the code mended, or None; what was changed)"""
    notes: list[str] = []
    lines = code.splitlines()
    kept = [l for l in lines if not l.strip().startswith("```")]
    if len(kept) != len(lines):
        notes.append("removed a ``` fence line")
        lines = kept
    for _ in range(tries):
        src = "\n".join(lines)
        e = _parse_error(src)
        if e is None:
            return (src + "\n", notes) if notes else (None, notes)
        n = (e.lineno or 1) - 1
        if not 0 <= n < len(lines):
            return None, notes
        msg = (e.msg or "").lower()
        col = max(0, (e.offset or 1) - 1)
        end = max(col + 1, (e.end_offset or col + 2) - 1) if e.end_lineno == e.lineno else len(lines[n])
        line = lines[n]
        cands: list[tuple[int, str, str]] = []                 # (line index, new line, what)
        if msg.startswith("unmatched") and col < len(line) and line[col] in ")]}":
            cands.append((n, line[:col] + line[col + 1:], f"line {n + 1}: removed a stray '{line[col]}'"))
        if "forgot a comma" in msg:
            for c in range(col + 1, min(end + 1, len(line))):
                if line[c - 1] not in " ,([{" and (line[c] == " " or line[c - 1] in ")]}'\"" or line[c] in "([{'\""
                                                    or line[c].isalnum() or line[c] == "_"):
                    cands.append((n, line[:c] + "," + line[c:], f"line {n + 1}: added a missing comma"))
        if "expected ':'" in msg:
            cands.append((n, line.rstrip() + ":", f"line {n + 1}: added a missing ':'"))
        if "never closed" in msg:
            opener = line[col] if col < len(line) else "("
            closer = {"(": ")", "[": "]", "{": "}"}.get(opener, ")")
            for m in range(n, min(n + 8, len(lines))):
                cands.append((m, lines[m].rstrip() + closer, f"line {m + 1}: closed a '{opener}' left open"))
        if "does not match opening parenthesis" in msg and col < len(line):
            want = re.search(r"opening parenthesis '(.)'", e.msg or "")
            if want:
                closer = {"(": ")", "[": "]", "{": "}"}[want.group(1)]
                cands.append((n, line[:col] + closer + line[col + 1:], f"line {n + 1}: '{line[col]}' made '{closer}'"))
        if "unterminated string" in msg:
            q = line[col] if col < len(line) and line[col] in "'\"" else '"'
            body = line.rstrip()
            tail = len(body) - len(body.rstrip(")]},:"))
            if tail:
                cands.append((n, body[:len(body) - tail] + q + body[len(body) - tail:], f"line {n + 1}: closed a string"))
            cands.append((n, body + q, f"line {n + 1}: closed a string"))
        done = False
        for i, new, what in cands:
            trial = lines[:i] + [new] + lines[i + 1:]
            e2 = _parse_error("\n".join(trial))
            if e2 is None or (e2.lineno or 0) > (e.lineno or 0):
                lines, done = trial, True
                notes.append(what)
                break
        if not done:
            return None, notes
    return None, notes


PATCH_SYSTEM = "You fix syntax errors in Python code (a Manim scene). You change only what the error needs."
PATCH = """This file has a syntax error: {msg}. Here are its lines {a}-{b}, numbered (the error is at or near line {n}):

{numbered}

Answer with only the corrected lines {a}-{b}, WITHOUT their numbers, in one ```python block: the same lines with the
error fixed, the same indentation, nothing else (no other lines, no explanation)."""


def syntax_line(error: str) -> int | None:
    m = re.match(r"syntax error, line (\d+)", error or "")
    return int(m.group(1)) if m else None


def patch_message(code: str, error: str) -> tuple[list[dict], tuple[int, int]]:
    """A fix for a syntax error that sends and gets back only the lines round it (a few hundred tokens, not the whole
    file again): the messages, and the lines (a, b) the answer replaces."""
    src = code.splitlines()
    n = syntax_line(error) or 1
    a, b = max(1, n - 20), min(len(src), n + 12)
    numbered = "\n".join(f"{k:5d}| {src[k - 1]}" for k in range(a, b + 1))
    msg = (error or "").splitlines()[0].replace("syntax error, ", "")
    return ([{"role": "system", "content": PATCH_SYSTEM},
             {"role": "user", "content": PATCH.format(msg=msg, a=a, b=b, n=n, numbered=numbered)}], (a, b))


def apply_patch(code: str, answer: str, window: tuple[int, int]) -> str:
    """The answer's lines put in place of lines a-b (any line numbers it kept taken off)."""
    a, b = window
    new = [re.sub(r"^\s{0,4}\d+\| ?", "", l) if re.match(r"^\s{0,4}\d+\|", l) else l
           for l in code_of(answer).rstrip("\n").splitlines()]
    src = code.splitlines()
    return "\n".join(src[:a - 1] + new + src[b:]) + "\n"


def _points(node) -> int:
    """How many typed-in points (tuples or lists of 2-3 numbers) a piece of code holds."""
    def num(x):
        return (isinstance(x, ast.Constant) and isinstance(x.value, (int, float))) or (
            isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.USub) and num(x.operand))
    return sum(1 for x in ast.walk(node) if isinstance(x, (ast.Tuple, ast.List)) and 2 <= len(x.elts) <= 3
               and all(num(e) for e in x.elts))


def hand_map(tree) -> str | None:
    """A refusal when the code draws a map by hand: a name of a place (or `coast`, `map`...) given to a shape, a list
    or a function of MAP_POINTS typed-in points or more."""
    for n in ast.walk(tree):
        names, body = [], None
        if isinstance(n, ast.Assign):
            names = [t.id for t in n.targets if isinstance(t, ast.Name)] + [
                t.attr for t in n.targets if isinstance(t, ast.Attribute)]
            body = n.value
        elif isinstance(n, ast.FunctionDef):
            names, body = [n.name], n
        if body is None:
            continue
        hit = next((x for x in names if MAP_WORDS.search(x)), None)
        if hit:
            k = _points(body)
            if k >= MAP_POINTS:
                return (f"refused: draws a map by hand (`{hit}`: {k} typed-in points). Never draw a country, coast or "
                        f"map yourself: use realmap's Map (m = Map(\"india\"); m[\"France\"]; m.highlight(...); "
                        f"m.pin(...); m.route(...)), which draws the real borders")
    return None


def check_file(path: Path) -> tuple[str | None, str | None, list[str]]:
    """check() on a scene file; a syntax slip mended in place first when it can be (repair(): no model call; the
    file as written kept beside it as scene.unrepaired.py). (why it cannot run, the Scene, what was mended)"""
    code = path.read_text()
    why, scene = check(code)
    if why and why.startswith("syntax error"):
        fixed, notes = repair(code)
        if fixed is not None:
            why2, scene2 = check(fixed)
            if why2 is None:
                path.with_name(path.stem + ".unrepaired.py").write_text(code)
                path.write_text(fixed)
                return None, scene2, notes
    return why, scene, []


def check(code: str) -> tuple[str | None, str | None]:
    """(what makes the code unrunnable here, or None; the Scene class to render)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        # the lines round it, so the error can be seen (and fixed) without opening the code
        src = code.splitlines()
        n = e.lineno or 0
        near = "\n".join(f"{'>' if k == n else ' '}{k:4d}| {src[k - 1]}" for k in range(max(1, n - 3), min(len(src), n + 2) + 1))
        return f"syntax error, line {n}: {e.msg}\n{near}", None
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            bad = [a.name for a in n.names if a.name.split(".")[0] not in ALLOWED]
            if bad:
                return f"refused: imports {', '.join(bad)}", None
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] not in ALLOWED:
            return f"refused: imports from {n.module}", None
        if isinstance(n, ast.Name) and n.id in BANNED:
            return f"refused: uses {n.id}", None
        if isinstance(n, ast.Attribute) and (n.attr.startswith("__") or n.attr in BANNED_ATTRS):
            return f"refused: reaches {n.attr}", None
    hand = hand_map(tree)
    if hand:
        return hand, None
    scenes = [c.name for c in tree.body if isinstance(c, ast.ClassDef)
              and any(getattr(b, "id", getattr(b, "attr", "")).endswith("Scene") for b in c.bases)]
    if not scenes:
        return "no Scene class in the code", None
    return None, ("Explainer" if "Explainer" in scenes else scenes[0])


def _env() -> dict:
    """The render's environment: realmap importable (this folder on its path)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(HERE) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def duration(f: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                                capture_output=True, text=True).stdout.strip() or 0)


def render_silent(work: Path, code_file: Path, scene: str, quality: str, procs: set | None = None) -> dict:
    """The scene rendered (Manim, its own process, a time limit) with no sound: {ok, seconds, silent, video_seconds,
    error}; its log in work/render.log."""
    media = work / "media"
    if media.exists():
        import shutil
        shutil.rmtree(media, ignore_errors=True)
    t = time.time()
    cmd = [PYTHON, "-m", "manim", "render", f"-q{quality}", "--disable_caching", "--media_dir", str(media),
           "-o", "silent", str(code_file), scene]
    p = subprocess.Popen(cmd, cwd=str(work), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=_env())
    if procs is not None:
        procs.add(p)
    try:
        out, _ = p.communicate(timeout=RENDER_TIMEOUT)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        out = (out or "") + f"\nstopped: the render ran past {RENDER_TIMEOUT} s"
    finally:
        if procs is not None:
            procs.discard(p)
    (work / "render.log").write_text(out or "")
    secs = round(time.time() - t, 1)
    silent = next(iter(media.rglob("silent.mp4")), None) if media.exists() else None
    if p.returncode != 0 or silent is None:
        lines = [l for l in (out or "").splitlines() if l.strip() and not l.startswith(("Animation", "\r"))]
        return {"ok": False, "seconds": secs, "error": "\n".join(lines[-14:])[-2500:] or "the render failed"}
    return {"ok": True, "seconds": secs, "silent": silent, "video_seconds": round(duration(silent), 2)}


def fit(silent: Path, seconds: float, out: Path) -> None:
    """A part's video made exactly `seconds` long (its last frame held, or its end cut), so the parts joined keep
    in step with the voice."""
    tmp = out.with_name(out.stem + ".tmp.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-vf",
                    f"tpad=stop_mode=clone:stop_duration={max(0.0, seconds) + 1:.3f},setpts=PTS-STARTPTS",
                    "-t", f"{seconds:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-pix_fmt", "yuv420p", str(tmp)], check=True)
    tmp.replace(out)                            # (whole or not at all: a restart never finds half a part)


def join(parts: list[Path], out: Path) -> None:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)],
                   check=True)
    lst.unlink(missing_ok=True)


def finish(job_dir: Path, silent: Path, voice: Path) -> float:
    """The voice laid under the video, and a strip of 8 frames across it: the video's length."""
    dur = duration(silent)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-i", str(voice), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", str(job_dir / "video.mp4")], check=True)
    n = 8
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-vf",
                    f"fps={n}/{max(dur, 1):.3f},scale=360:-1,tile={n // 2}x2", "-frames:v", "1",
                    str(job_dir / "frames.jpg")], check=False)
    return round(dur, 2)


def render(job_dir: Path, scene: str, quality: str, voice: Path, procs: set | None = None) -> dict:
    """The scene rendered, the voice laid under it, a strip of frames. {ok, seconds, video_seconds, error}"""
    for old in ("video.mp4", "frames.jpg", "render.log"):
        (job_dir / old).unlink(missing_ok=True)
    r = render_silent(job_dir, job_dir / "scene.py", scene, quality, procs)
    if not r["ok"]:
        return r
    return {"ok": True, "seconds": r["seconds"], "video_seconds": finish(job_dir, r["silent"], voice)}
