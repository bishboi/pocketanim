export type Attempt = { kind: "write" | "fix"; cost: number; tokens_in?: number; tokens_out?: number; seconds: number; at: number };

export type Job = {
  id: string; model: string; status: "queued" | "writing" | "rendering" | "done" | "failed" | "stopped";
  stage?: "call" | "check" | "render" | "done"; error?: string | null; attempts: Attempt[]; cost?: number; lines?: number;
  first_try?: boolean; fixed?: boolean; edited?: boolean; render_seconds?: number; video_seconds?: number; drift?: number;
  rating: number | null; notes: string; has_video?: boolean; has_frames?: boolean; has_code?: boolean; started?: number;
};

export type Test = {
  id: string; title: string; created: number; voice_name: string; language: string; quality: string; prompt: string;
  voice: { status: string; seconds?: number; lines?: number; took?: number; error?: string };
  jobs: Job[];
};

export type TestView = { test: Test; status: string; narration: string; lines: { text: string; start: number; end: number }[] | null;
                         seconds: number | null };

export type TestRow = { id: string; title: string; created: number; status: string; cost: number; models: number; rendered: number };

export type Config = { voices: string[]; prompt: string; models: string[]; key: boolean; env_files: string[]; python: string; python_ok: boolean };

export type ModelInfo = { id: string; name: string; context: number; in: number; out: number };

export type Summary = { model: string; jobs: number; first_try_rate: number; rendered_rate: number; avg_cost: number;
                        avg_rating: number | null; rated: number; avg_drift: number | null; avg_write_seconds: number | null };
