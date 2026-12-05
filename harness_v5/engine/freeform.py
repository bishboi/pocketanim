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
- show the ideas with shapes, simple drawn objects (built from Manim primitives), diagrams, maps drawn simply, arrows,
  numbers that count, motion; short on-screen words only (titles, labels of 1-4 words): the voice says the rest;
- keep everything inside the frame (x from -7 to 7, y from -4 to 4) with margins, nothing overlapping by accident,
  text large enough to read on a phone (font_size 28 or more); remove or transform what is done before adding more;
- the look: background "#EFE4C8" (cream paper), ink "#1D1C1A", accent "#F7C514" (yellow), also "#D35836" (coral),
  "#2E7D74" (teal), "#2F3B4C" (navy), "#5B8C3A" (green), "#8DB3C7" (sky); bold sans font for titles.

Constraints: import only from manim, numpy, math and random. No external files, no images, no SVGs, no sound calls,
no LaTeX (Tex, MathTex and DecimalNumber's LaTeX are not installed: use Text, and Integer/DecimalNumber only via
Text you update yourself). The camera is the default Scene camera (no MovingCameraScene). Answer with only the code
in one ```python block."""

FIX = """The scene you wrote did not render. Here is the error (the end of Manim's output):

{error}

Answer with the whole corrected file, in one ```python block, keeping everything else as it was."""

ALLOWED = {"manim", "numpy", "math", "random"}
BANNED = {"open", "exec", "eval", "compile", "__import__", "subprocess", "os", "sys", "shutil", "socket", "requests",
          "urllib", "pathlib", "globals", "locals", "getattr", "setattr", "delattr", "input", "breakpoint"}


def narration_message(words: dict) -> str:
    lines = "\n".join(f"{l['start']:6.2f}-{l['end']:6.2f}  {l['text']}" for l in words["lines"])
    return f"TOTAL DURATION: {words['seconds']:.2f} seconds\nNARRATION (start-end seconds, line):\n{lines}"


def chat(model: str, messages: list[dict]) -> tuple[str, dict, float]:
    """One OpenRouter call: (its text, its usage with cost, seconds)."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("no OPENROUTER_API_KEY: put it in harness_v5/.env.local")
    body = {"model": model, "messages": messages, "max_tokens": MAX_TOKENS, "usage": {"include": True}}
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "X-Title": "pocketanim harness v5"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"OpenRouter said {e.code}: {e.read().decode(errors='replace')[:400]}") from e
    if "choices" not in out:
        raise RuntimeError(f"no answer: {json.dumps(out)[:400]}")
    return out["choices"][0]["message"].get("content") or "", out.get("usage") or {}, time.time() - t


def code_of(text: str) -> str:
    """The code in an answer: its (longest) ```python block, else the whole answer."""
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len)
    m = re.search(r"```(?:python|py)?\s*\n(.*)$", text, re.S)          # an unclosed block (the answer cut off)
    return m.group(1) if m else text


def check(code: str) -> tuple[str | None, str | None]:
    """(what makes the code unrunnable here, or None; the Scene class to render)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"syntax error, line {e.lineno}: {e.msg}", None
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            bad = [a.name for a in n.names if a.name.split(".")[0] not in ALLOWED]
            if bad:
                return f"refused: imports {', '.join(bad)}", None
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] not in ALLOWED:
            return f"refused: imports from {n.module}", None
        if isinstance(n, ast.Name) and n.id in BANNED:
            return f"refused: uses {n.id}", None
        if isinstance(n, ast.Attribute) and n.attr.startswith("__"):
            return f"refused: reaches {n.attr}", None
    scenes = [c.name for c in tree.body if isinstance(c, ast.ClassDef)
              and any(getattr(b, "id", getattr(b, "attr", "")).endswith("Scene") for b in c.bases)]
    if not scenes:
        return "no Scene class in the code", None
    return None, ("Explainer" if "Explainer" in scenes else scenes[0])


def render(job_dir: Path, scene: str, quality: str, voice: Path, procs: set | None = None) -> dict:
    """The scene rendered (Manim, its own process, a time limit), the voice laid under it, a strip of frames.
    {ok, seconds, video_seconds, error}"""
    for old in ("video.mp4", "frames.jpg", "render.log"):
        (job_dir / old).unlink(missing_ok=True)
    media = job_dir / "media"
    t = time.time()
    cmd = [PYTHON, "-m", "manim", "render", f"-q{quality}", "--disable_caching", "--media_dir", str(media),
           "-o", "silent", str(job_dir / "scene.py"), scene]
    p = subprocess.Popen(cmd, cwd=str(job_dir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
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
    (job_dir / "render.log").write_text(out or "")
    secs = round(time.time() - t, 1)
    silent = next(iter(media.rglob("silent.mp4")), None) if media.exists() else None
    if p.returncode != 0 or silent is None:
        lines = [l for l in (out or "").splitlines() if l.strip() and not l.startswith(("Animation", "\r"))]
        return {"ok": False, "seconds": secs, "error": "\n".join(lines[-14:])[-2500:] or "the render failed"}
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                str(silent)], capture_output=True, text=True).stdout.strip() or 0)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-i", str(voice), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", str(job_dir / "video.mp4")], check=True)
    n = 8
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-vf",
                    f"fps={n}/{max(dur, 1):.3f},scale=360:-1,tile={n // 2}x2", "-frames:v", "1",
                    str(job_dir / "frames.jpg")], check=False)
    return {"ok": True, "seconds": secs, "video_seconds": round(dur, 2)}
