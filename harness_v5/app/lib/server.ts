// Server-side helpers for the Node routes: where the engine listens and where the tests live on disk.
import { resolve } from "node:path";

export const ENGINE = `http://127.0.0.1:${process.env.V5_ENGINE_PORT || "8500"}`;
export const RUNS = resolve(process.cwd(), "..", "runs");
export const BOOKS = resolve(process.cwd(), "..", "books");
