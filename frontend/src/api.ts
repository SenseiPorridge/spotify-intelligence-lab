// Thin client for the local API. Types mirror backend/sil/spec.py and engine.py.

export type Measure = "hours" | "minutes" | "plays" | "streams" | "skip_rate" | "tracks" | "artists" | "albums";
export type Grain = "year" | "quarter" | "month" | "week" | "day" | "hour" | "weekday";

export interface Spec {
  measure: Measure;
  time_grain: Grain | null;
  split_by: string | null;
  top_n: number | null;
  artists: string[];
  exclude_artists: string[];
  tracks: string[];
  albums: string[];
  shows: string[];
  date_from: string | null;
  date_to: string | null;
  period_label: string | null;
  weekdays: number[];
  hours: number[];
  countries: string[];
  media: "music" | "podcast" | "audiobook" | "all";
  exclude_skipped: boolean;
  combine: boolean;
  percent: boolean;
  cumulative: boolean;
}

export interface Result {
  spec: Spec;
  view: "number" | "bar" | "line" | "heatmap" | "table";
  measure_label: string;
  columns: string[];
  rows: (string | number | null)[][];
  series: string[];
  x_values: (string | number)[];
  total: number | null;
  sql: string;
  params: unknown[];
  notes: string[];
}

export interface Chip { field: string; label: string; value?: string }

export interface Answer {
  spec: Spec | null;
  chips: Chip[];
  interpretation?: string;
  result: Result | null;
  error: string | null;
  warning?: string | null;
  unknown?: string[];
  suggestions?: string[];
  is_followup?: boolean;
}

async function j<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { msg = (await res.json()).detail ?? msg; } catch { /* keep status text */ }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

const post = (url: string, body: unknown) =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  status: () => fetch("/api/status").then((r) => j<any>(r)),
  dashboard: () => fetch("/api/dashboard").then((r) => j<any>(r)),
  quality: () => fetch("/api/quality").then((r) => j<any>(r)),
  ask: (text: string, previous: Spec | null) => post("/api/ask", { text, previous }).then((r) => j<Answer>(r)),
  query: (spec: Spec) => post("/api/query", { spec }).then((r) => j<Answer>(r)),
  entities: (q: string) => fetch(`/api/entities?q=${encodeURIComponent(q)}`).then((r) => j<{ kind: string; name: string }[]>(r)),
  importFiles: (files: FileList | File[]) => {
    const fd = new FormData();
    Array.from(files).forEach((f) => fd.append("files", f));
    return fetch("/api/import", { method: "POST", body: fd }).then((r) => j<any>(r));
  },
  setTimezone: (timezone: string) => post("/api/settings/timezone", { timezone }).then((r) => j<any>(r)),
};

export const fmt = (v: unknown, digits = 1): string => {
  if (typeof v !== "number") return v == null ? "" : String(v);
  if (Number.isInteger(v)) return v.toLocaleString("en-GB");
  return v.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
};

export const fmtDate = (s: string) => {
  const d = new Date(s + "T00:00:00");
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
};
