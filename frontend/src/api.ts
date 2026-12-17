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
  genres?: string[];
  released_from?: number | null;
  released_to?: number | null;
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
  entities?: (Entity | null)[];
}

export type Entity = { kind: "artist"; artist: string } | { kind: "track"; artist: string; track: string };

export interface Saved { id: number; title: string; question: string | null; spec: Spec; pinned: boolean; created_at: string }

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
  ai_note?: string | null;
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
  dashboard: (from?: string | null, to?: string | null) => {
    const q = new URLSearchParams();
    if (from) q.set("date_from", from);
    if (to) q.set("date_to", to);
    return fetch(`/api/dashboard?${q}`).then((r) => j<any>(r));
  },
  artist: (name: string) => fetch(`/api/artist?name=${encodeURIComponent(name)}`).then((r) => j<any>(r)),
  track: (artist: string, track: string) =>
    fetch(`/api/track?artist=${encodeURIComponent(artist)}&track=${encodeURIComponent(track)}`).then((r) => j<any>(r)),
  top: (kind: string, from: string | null, to: string | null, sort: string) => {
    const q = new URLSearchParams({ kind, sort, limit: "100" });
    if (from) q.set("date_from", from);
    if (to) q.set("date_to", to);
    return fetch(`/api/top?${q}`).then((r) => j<any>(r));
  },
  recap: (year: number) => fetch(`/api/recap?year=${year}`).then((r) => j<any>(r)),
  periodRecap: (kind: string, key: string | null) => fetch(`/api/recap/period?kind=${kind}${key ? `&key=${key}` : ""}`).then((r) => j<any>(r)),
  activity: (year: number) => fetch(`/api/activity?year=${year}`).then((r) => j<any>(r)),
  habits: () => fetch("/api/habits").then((r) => j<any>(r)),
  discovery: () => fetch("/api/discovery").then((r) => j<any>(r)),
  history: (q: string, from: string | null, to: string | null, offset: number) => {
    const p = new URLSearchParams({ q, offset: String(offset), limit: "50" });
    if (from) p.set("date_from", from);
    if (to) p.set("date_to", to);
    return fetch(`/api/history?${p}`).then((r) => j<any>(r));
  },
  album: (artist: string, album: string) =>
    fetch(`/api/album?artist=${encodeURIComponent(artist)}&album=${encodeURIComponent(album)}`).then((r) => j<any>(r)),
  saved: () => fetch("/api/saved").then((r) => j<Saved[]>(r)),
  save: (title: string, question: string | null, spec: Spec, pinned = false) =>
    post("/api/saved", { title, question, spec, pinned }).then((r) => j<{ id: number }>(r)),
  updateSaved: (id: number, patch: Partial<Pick<Saved, "title" | "pinned" | "spec">>) =>
    fetch(`/api/saved/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) }).then((r) => j<any>(r)),
  deleteSaved: (id: number) => fetch(`/api/saved/${id}`, { method: "DELETE" }).then((r) => j<any>(r)),
  backups: () => fetch("/api/backups").then((r) => j<{ folder: string; backups: any[] }>(r)),
  createBackup: () => fetch("/api/backups", { method: "POST" }).then((r) => j<any>(r)),
  restoreNamed: (name: string) => fetch(`/api/backups/${encodeURIComponent(name)}/restore`, { method: "POST" }).then((r) => j<any>(r)),
  restoreUpload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch("/api/restore", { method: "POST", body: fd }).then((r) => j<any>(r));
  },
  insights: (asOf: string | null) => fetch(`/api/insights${asOf ? `?as_of=${asOf}` : ""}`).then((r) => j<any>(r)),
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
  musicData: () => fetch("/api/musicdata").then((r) => j<any>(r)),
  musicStart: (limit: number | null = null) => post("/api/musicdata/start", { limit }).then((r) => j<any>(r)),
  musicStop: () => post("/api/musicdata/stop", {}).then((r) => j<any>(r)),
  musicClear: () => fetch("/api/musicdata", { method: "DELETE" }).then((r) => j<any>(r)),
  genres: (from: string | null, to: string | null) => {
    const q = new URLSearchParams();
    if (from) q.set("date_from", from);
    if (to) q.set("date_to", to);
    return fetch(`/api/genres?${q}`).then((r) => j<any>(r));
  },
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
