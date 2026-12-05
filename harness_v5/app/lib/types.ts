export type Attempt = { kind: "write" | "fix"; cost: number; tokens_in?: number; tokens_out?: number; seconds: number; at: number;
                        part?: number; continued?: number };

export type JobPart = { k: number; start: number; end: number; status: string; stage?: string; error?: string | null; lines?: number;
                        cost?: number; render_seconds?: number; video_seconds?: number; drift?: number; fixed?: boolean; edited?: boolean;
                        has_code?: boolean; auto_fixed?: boolean; repaired?: string[] };
export type Part = { k: number; from: number; to: number; start: number; end: number };

export type Job = {
  id: string; model: string; status: "queued" | "writing" | "rendering" | "done" | "failed" | "stopped";
  stage?: "call" | "check" | "render" | "done"; error?: string | null; attempts: Attempt[]; cost?: number; lines?: number;
  first_try?: boolean; fixed?: boolean; edited?: boolean; render_seconds?: number; video_seconds?: number; drift?: number;
  rating: number | null; notes: string; has_video?: boolean; has_frames?: boolean; has_code?: boolean; started?: number;
  parts?: JobPart[]; repaired?: string[];
};

export type Test = {
  book?: { id: string; title: string; script: string; video: number; pages: string };
  id: string; title: string; created: number; voice_name: string; language: string; quality: string; prompt: string;
  voice: { status: string; seconds?: number; lines?: number; took?: number; error?: string };
  jobs: Job[];
  parts?: Part[] | null; split?: { seconds: number }; auto_fix?: boolean;
};

export type TestView = { test: Test; status: string; narration: string; lines: { text: string; start: number; end: number }[] | null;
                         seconds: number | null };

export type TestRow = { id: string; title: string; created: number; status: string; cost: number; models: number; rendered: number };

export type Config = { voices: string[]; prompt: string; models: string[]; key: boolean; env_files: string[]; python: string; python_ok: boolean;
                       datalab: boolean; script_model: string; languages: { code: string; name: string }[] };

export type BookRow = { id: string; title: string; created: number; pages: number; status: string; cost: number; scripts: number;
                        videos: number; built: number };
export type Section = { title: string; level: number; from: number; to: number };
export type BookVideo = { title: string; narration: string; test: string | null; tests?: string[]; plan?: string; minutes?: number;
                          target_words?: number; words?: number; expanded?: boolean;
                          test_info?: { status: string; models: number; rendered: number; cost: number } | null };
export type Script = { id: string; from: number; to: number; title: string; status: string; started: number; seconds?: number;
                       error?: string; cost?: number; tokens_in?: number; tokens_out?: number;
                       settings: { model: string; videos: number; seconds: number; notes: string; language: string; long?: boolean; minutes?: number;
                                   mode?: "series" | "long" | "quick" };
                       calls?: { what: string; cost: number }[]; series?: string;
                       chapters?: { title: string; minutes: number; words: number }[];
                       videos: BookVideo[] };
export type Book = { id: string; title: string; name: string; created: number; pages: number; status: string; cost: number;
                     sections: Section[]; scripts: Script[];
                     read: { status: string; error?: string; cached?: boolean; chars?: number; cost?: number; seconds?: number;
                             from_headings?: boolean } };
export type BookView = { book: Book; busy: boolean };

export type ModelInfo = { id: string; name: string; context: number; in: number; out: number };

export type Summary = { model: string; jobs: number; first_try_rate: number; rendered_rate: number; avg_cost: number;
                        avg_rating: number | null; rated: number; avg_drift: number | null; avg_write_seconds: number | null };
