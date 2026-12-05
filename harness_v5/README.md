# harness v5: free-form Manim, one pass

Can a model write a whole explainer video as raw Manim in one call, with no feedback loop? Each test speaks one
narration (Piper or Gemini voice, each line timed with Whisper), then every model picked writes `class Explainer(Scene)`
synced to those line times in ONE call. The code is safety-checked (imports only manim/numpy/math/random), rendered
exactly as written, and the voice is laid under it. Nothing is mended unless you press **Fix once** (one more call
with the error) or edit the code by hand; both are counted apart from the first try.

## Maps

Scenes never draw maps by hand: `from realmap import Map` gives real ones (harness v3's geo.py: Natural Earth, and
historical-basemaps for the states of a year), as ordinary Manim shapes: `m = Map("europe", year=1500)`,
`m["France"]`, `m.highlight("Bengal")`, `m.pin("Calicut")`, `m.route(["Lisbon", "Calicut"])`, `m.river("Ganges")`.
The check refuses a shape of many typed-in points named like a place (`india_outline`, `coast`...): the job fails
at the check, so it counts against the model's first try, and Fix once is told to use realmap.

## Long videos

- **Parts**: a voice longer than 1.25 x the part length ("Long videos": 1.5/2/3/4 min, 3 by default, or always one
  pass) is cut into the fewest even parts, each cut at a gap between lines (at a chapter's start where one is near):
  a video of up to ~3.75 min is written in one pass, a 9-minute one in 3 parts. Each part is written by its own call,
  all at once, told the whole narration and its own lines on its own clock; each is rendered by itself, held or cut
  to its exact length (so the joined video keeps in step with the voice), and the parts are joined. A failed part is
  fixed by itself, and each part's code can be edited.
- **Syntax errors**: the prompt asks for plain code built from small helper methods (short statements, brackets
  closed where they open). A slip is first mended with no call (a stray or missing bracket, comma, colon or quote, a
  fence line: each edit kept only if the file then parses; the file as written is kept as scene.unrepaired.py, and
  the job says "syntax mended"). One that is left is fixed by sending only the ~30 lines round it and putting back
  the lines the model returns (a few hundred tokens, not the whole file written again).
- **Auto fix** (on by default): a job, or a part of a long one, that fails at its check or render gets one fix call
  with its error (a syntax error is shown with the lines round it), once, whatever comes of it. It is counted as a fix:
  the first try stays as it was. Off: nothing is mended unless asked.
- **Restarts**: a render the server was running when it stopped is started again from the code on disk when it comes
  back (parts already rendered are kept); a call it was waiting on is marked failed (Fix calls again).
- **Cut-off answers**: an answer that stops at the length limit is continued (`V5_CONTINUES`, 3) and counted.
- **Transcript length** (a book's "Length"):
  - *several videos, each written by itself* (the default): one call plans the series (as many videos as the pages
    need, or the number chosen, each about the minutes chosen: 4 by default), then each video is written by its own
    call, all at once, to its length in words (`V5_WORDS_A_MINUTE`, 135: the voice's pace) and told what the others
    cover. A video that comes back under 80% of its length is written again at full length (one more call). Videos
    of 2.5 minutes or more mark their sections (`# Section`), where long videos are cut into parts.
  - *one long video (chapters)*: the chapters planned in one call, then each chapter written by its own call.
  - *quick*: a few short videos in one call (the old way).

## From a PDF

Upload a PDF on the home page ("From a PDF"). Datalab reads it (`DATALAB_API_KEY`; harness v3's reader, its result
cached by the PDF's hash), and its sections come from its headings. Pick a section or a page range, how many videos
and how long each, the language and the script model (`V5_MODEL_SCRIPT`, else `V3_MODEL_SCRIPT`), and one call writes
the transcript with harness v3's script prompt. Edit any video's title or narration, then **Build**: each video becomes
a test with the models, voice and quality you picked. Books live in `harness_v5/books/<id>/`.

## Run

    harness_v3/setup.sh                 # once: the Python venv (.venv3) with Manim, Piper, Whisper
    cd harness_v5/app && npm install && npm run dev
    open http://localhost:3500

Keys: `OPENROUTER_API_KEY` in `harness_v5/.env.local` (git-ignored; harness_v3's or harness_v2/app's `.env.local`
is read too). `GEMINI_API_KEY` adds the Gemini voices.

Settings (env): `V5_PYTHON` (default `../.venv3/bin/python`), `V5_MODELS` (the default picks, comma-separated),
`V5_RENDER_JOBS` (renders at once), `V5_ENGINE_PORT` (8500), `V5_PART_SECONDS` (180), `V5_SPLIT_AT` (1.25),
`V5_CONTINUES` (3), `V5_MAX_TOKENS` (32000).

## What is where

- `engine/freeform.py`: the prompt, the call, the safety check, the render.
- `engine/tests.py`: tests and their jobs (one per model) in `runs/<id>/`, run in threads.
- `engine/realmap.py`: real maps for the scenes.
- `engine/books.py`: PDFs read, scripted into narrations, and built as tests.
- `engine/server.py`: the engine's local JSON API (127.0.0.1 only).
- `app/`: Next.js. `/api/*` forwards to the engine, `/api/models` lists OpenRouter's models with prices,
  `/files/<id>/...` serves a run's videos, frames, code and logs.

Each job's card shows: first try yes/no, cost, tokens, writing and render time, lines of code, drift (the video's
length minus the voice's), the video, a frames strip, its code (editable), the model's answer and the render log, and
a 1-5 rating with notes. "Models compared" on the home page totals every model across every test.
