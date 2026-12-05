# harness v5: free-form Manim, one pass

Can a model write a whole explainer video as raw Manim in one call, with no feedback loop? Each test speaks one
narration (Piper or Gemini voice, each line timed with Whisper), then every model picked writes `class Explainer(Scene)`
synced to those line times in ONE call. The code is safety-checked (imports only manim/numpy/math/random), rendered
exactly as written, and the voice is laid under it. Nothing is mended unless you press **Fix once** (one more call
with the error) or edit the code by hand; both are counted apart from the first try.

## Run

    harness_v3/setup.sh                 # once: the Python venv (.venv3) with Manim, Piper, Whisper
    cd harness_v5/app && npm install && npm run dev
    open http://localhost:3500

Keys: `OPENROUTER_API_KEY` in `harness_v5/.env.local` (git-ignored; harness_v3's or harness_v2/app's `.env.local`
is read too). `GEMINI_API_KEY` adds the Gemini voices.

Settings (env): `V5_PYTHON` (default `../.venv3/bin/python`), `V5_MODELS` (the default picks, comma-separated),
`V5_RENDER_JOBS` (renders at once), `V5_ENGINE_PORT` (8500).

## What is where

- `engine/freeform.py`: the prompt, the call, the safety check, the render.
- `engine/tests.py`: tests and their jobs (one per model) in `runs/<id>/`, run in threads.
- `engine/server.py`: the engine's local JSON API (127.0.0.1 only).
- `app/`: Next.js. `/api/*` forwards to the engine, `/api/models` lists OpenRouter's models with prices,
  `/files/<id>/...` serves a run's videos, frames, code and logs.

Each job's card shows: first try yes/no, cost, tokens, writing and render time, lines of code, drift (the video's
length minus the voice's), the video, a frames strip, its code (editable), the model's answer and the render log, and
a 1-5 rating with notes. "Models compared" on the home page totals every model across every test.
