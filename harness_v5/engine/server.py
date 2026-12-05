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
        path = self.path.split("?", 1)[0].rstrip("/")
        try:
            if method == "GET" and path == "/api/config":
                return self._json({"voices": T.voices(), "prompt": F.PROMPT, "models": DEFAULT_MODELS,
                                   "key": bool(os.environ.get("OPENROUTER_API_KEY")), "env_files": READ,
                                   "python": F.PYTHON, "python_ok": Path(F.PYTHON).exists()})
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
                        j["has_code"] = (jd / "scene.py").exists()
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
                    threading.Thread(target=T.render_job, args=(tid, jid), daemon=True).start()
                elif what == "code" and method == "PUT":
                    T.save_code(tid, jid, str(b.get("code") or ""))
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
    T.restore()
    print(f"harness v5 engine on http://127.0.0.1:{a.port} (keys from: {', '.join(Path(f).name for f in READ) or 'the environment'})",
          flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
