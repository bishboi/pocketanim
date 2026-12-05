// Starts the engine (Python: the tests' voice, model calls and renders, on 127.0.0.1:8500) and the Next.js app
// (http://localhost:3500) together; stopping this stops both. `--prod` runs `next start` (after `npm run build`).
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const app = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const repo = resolve(app, "..", "..");
const python = process.env.V5_PYTHON || join(repo, ".venv3", "bin", "python");
const enginePort = process.env.V5_ENGINE_PORT || "8500";
const appPort = process.env.PORT || "3500";
const prod = process.argv.includes("--prod");

if (!existsSync(python)) {
  console.error(`no Python at ${python}: run harness_v3/setup.sh once (it makes ../.venv3 with Manim), or set V5_PYTHON`);
  process.exit(1);
}
const kids = [];
const run = (cmd, args, opts) => {
  const p = spawn(cmd, args, { stdio: "inherit", ...opts });
  p.on("exit", (code) => { for (const k of kids) if (k !== p) k.kill(); process.exit(code ?? 0); });
  kids.push(p);
  return p;
};
run(python, [join(app, "..", "engine", "server.py"), "--port", enginePort], { env: { ...process.env, V5_PYTHON: python } });
run(process.execPath, [join(app, "node_modules", "next", "dist", "bin", "next"), prod ? "start" : "dev", "-p", appPort],
    { cwd: app, env: { ...process.env, V5_ENGINE_PORT: enginePort } });
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => { for (const k of kids) k.kill(sig); });
