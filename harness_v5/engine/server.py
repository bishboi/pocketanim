"""The engine's local JSON API (standard library only), which the Next.js app's Node routes call. It holds the tests'
background work (the voice, the model calls, the renders) in one long-lived process, so Stop can kill what it started.
Listens on 127.0.0.1 only (V5_ENGINE_PORT, 8500).

    GET    /api/config                            voices, the default prompt, the default models, whether a key is set
    GET    /api/tests                             every test (newest first)
    POST   /api/tests                             {title, narration, models[], voice, quality, prompt?}: a new test
    GET    /api/tests/<id>                        the test (its jobs), its narration and its voice's lines
    DELETE /api/tests/<id>                        the test, stopped and removed
    POST   /api/tests/<id>/stop                   stop its voice, calls' renders and queued jobs
    POST   /api/tests/<id>/models                 {models[]}: more models on the same narration and voice
    POST   /api/tests/<id>/jobs/<jid>/fix         one more call with the render's error (the fix is counted as such)
    POST   /api/tests/<id>/jobs/<jid>/render      the job's code rendered again as it is
    PUT    /api/tests/<id>/jobs/<jid>/code        {code}: a hand edit, rendered with no model call
    POST   /api/tests/<id>/jobs/<jid>/rate        {rating 1-5, notes}
    GET    /api/summary                           every model across every test

    GET    /api/books                             every book (a PDF read, scripted into narrations)
    POST   /api/books?name=FILE.pdf               the PDF's bytes as the body: kept and read by Datalab
    GET    /api/books/<id>                        the book: its sections, scripts, and each video's test
    DELETE /api/books/<id>                        the book removed (its tests stay)
    POST   /api/books/<id>/read                   read the PDF again
    GET    /api/books/<id>/pages?from=A&to=B      the pages' text
    POST   /api/books/<id>/scripts                {from, to, model, videos, seconds, notes, language}: a script
    DELETE /api/books/<id>/scripts/<sid>          the script removed
    PUT    /api/books/<id>/scripts/<sid>/videos/<k>  {title, narration}: a video's narration edited
    POST   /api/books/<id>/scripts/<sid>/build    {video?, models, voice, quality, prompt?}: tests made from it
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import env  # noqa: E402

READ = env.load()

import freeform as F  # noqa: E402
import tests as T  # noqa: E402
import books as B  # noqa: E402
from urllib.parse import parse_qs  # noqa: E402

DEFAULT_MODELS = [m.strip() for m in os.environ.get(
    "V5_MODELS", "openai/gpt-6.2-sol,anthropic/claude-sonnet-5.5,deepseek/deepseek-v4-pro,openai/gpt-6-luna").split(",")
    if m.strip()]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quiet
        pass

    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def _route(self, method: str) -> None:
        path, _, qs = self.path.partition("?")
        path = path.rstrip("/")
        q = {k: v[0] for k, v in parse_qs(qs).items()}
        try:
            if path.startswith("/api/books"):
                return self._books(method, path, q)
            if method == "GET" and path == "/api/config":
                return self._json({"voices": T.voices(), "prompt": F.PROMPT, "models": DEFAULT_MODELS,
                                   "key": bool(os.environ.get("OPENROUTER_API_KEY")), "env_files": READ,
                                   "python": F.PYTHON, "python_ok": Path(F.PYTHON).exists(),
                                   "datalab": bool(os.environ.get("DATALAB_API_KEY", "").strip()),
                                   "script_model": B.script_model(),
                                   "languages": [{"code": k, "name": v} for k, v in B.langs.NAMES.items()]})
            if method == "GET" and path == "/api/tests":
                return self._json(T.all_tests())
            if method == "POST" and path == "/api/tests":
                return self._json(T.create(self._body()))
            if method == "GET" and path == "/api/summary":
                return self._json(T.summary())
            m = re.fullmatch(r"/api/tests/([\w-]+)", path)
            if m:
                tid = m.group(1)
                if not (T.tdir(tid) / "test.json").exists():
                    return self._json({"error": "no such test"}, 404)
                if method == "DELETE":
                    T.delete(tid)
                    return self._json({"ok": True})
                if method == "GET":
                    d = T.tdir(tid)
                    words = json.loads((d / "words.json").read_text()) if (d / "words.json").exists() else None
                    t = T.load(tid)
                    for j in t["jobs"]:
                        jd = d / j["id"]
                        j["has_video"] = (jd / "video.mp4").exists()
                        j["has_frames"] = (jd / "frames.jpg").exists()
                        j["has_code"] = (jd / "scene.py").exists() or (jd / "parts" / "1" / "scene.py").exists()
                        for p in j.get("parts") or []:
                            p["has_code"] = (jd / "parts" / str(p["k"]) / "scene.py").exists()
                    return self._json({"test": t, "status": T.status(t),
                                       "narration": (d / "narration.txt").read_text() if (d / "narration.txt").exists() else "",
                                       "lines": (words or {}).get("lines"), "seconds": (words or {}).get("seconds")})
            m = re.fullmatch(r"/api/tests/([\w-]+)/(stop|models)", path)
            if m and method == "POST":
                tid, what = m.groups()
                if what == "stop":
                    T.stop(tid)
                else:
                    T.add_models(tid, [str(x) for x in self._body().get("models") or []])
                return self._json({"ok": True})
            m = re.fullmatch(r"/api/tests/([\w-]+)/jobs/(j\d+)/(fix|render|code|rate)", path)
            if m:
                tid, jid, what = m.groups()
                b = self._body()
                if what == "fix" and method == "POST":
                    T.fix_once(tid, jid)
                elif what == "render" and method == "POST":
                    # (a test in parts: the parts whose video is missing or older than their code, then the join)
                    threading.Thread(target=T.render_job, args=(tid, jid, None, b.get("force") is True),
                                     daemon=True).start()
                elif what == "code" and method == "PUT":
                    T.save_code(tid, jid, str(b.get("code") or ""), int(b["part"]) if b.get("part") else None)
                elif what == "rate" and method == "POST":
                    T.rate(tid, jid, b.get("rating"), b.get("notes") or "")
                else:
                    return self._json({"error": "not found"}, 404)
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        except (ValueError, RuntimeError) as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    def _books(self, method: str, path: str, q: dict):
        if path == "/api/books":
            if method == "GET":
                return self._json(B.listing())
            if method == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                if n > 200 * 1024 * 1024:
                    raise ValueError("the PDF is over 200 MB")
                return self._json(B.add(q.get("name") or "book.pdf", self.rfile.read(n) if n else b""))
        m = re.fullmatch(r"/api/books/([\w-]+)(/.*)?", path)
        if not m:
            return self._json({"error": "not found"}, 404)
        bid, rest = m.group(1), m.group(2) or ""
        if not (B.bdir(bid) / "book.json").exists():
            return self._json({"error": "no such book"}, 404)
        if rest == "" and method == "GET":
            return self._json(B.view(bid))
        if rest == "" and method == "DELETE":
            B.delete(bid)
            return self._json({"ok": True})
        if rest == "/read" and method == "POST":
            B.reread(bid)
            return self._json({"ok": True})
        if rest == "/pages" and method == "GET":
            return self._json({"text": B.pages_text(bid, int(q.get("from") or 1), int(q.get("to") or 1), 400000)})
        if rest == "/scripts" and method == "POST":
            return self._json({"id": B.script(bid, self._body())})
        m = re.fullmatch(r"/scripts/(\w+)(?:/videos/(\d+)|/(build))?", rest)
        if m:
            sid, k, build = m.groups()
            if k is not None and method == "PUT":
                b = self._body()
                B.set_video(bid, sid, int(k), str(b.get("title") or ""), str(b.get("narration") or ""))
                return self._json({"ok": True})
            if build and method == "POST":
                b = self._body()
                v = b.get("video")
                return self._json({"tests": B.build(bid, sid, None if v in (None, "") else int(v), b)})
            if k is None and not build and method == "DELETE":
                B.delete_script(bid, sid)
                return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_DELETE(self):
        self._route("DELETE")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("V5_ENGINE_PORT", "8500")))
    a = ap.parse_args()
    T.RUNS.mkdir(parents=True, exist_ok=True)
    for tid, jid in T.restore():                # renders a restart cut short, started again from their code
        threading.Thread(target=T.render_job, args=(tid, jid), daemon=True).start()
    B.BOOKS.mkdir(parents=True, exist_ok=True)
    B.restore()
    print(f"harness v5 engine on http://127.0.0.1:{a.port} (keys from: {', '.join(Path(f).name for f in READ) or 'the environment'})",
          flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
