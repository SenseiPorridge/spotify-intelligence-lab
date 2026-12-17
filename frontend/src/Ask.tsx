import { useEffect, useRef, useState } from "react";
import { api, fmt, type Answer, type Chip, type Grain, type Measure, type Result, type Spec } from "./api";
import { Chart, xLabel } from "./Chart";
import { go, href } from "./nav";
import { SaveButton } from "./Saved";
import { VoiceButton } from "./Voice";

const MEASURES: [Measure, string][] = [
  ["hours", "Hours"], ["minutes", "Minutes"], ["plays", "Plays (30s+)"], ["streams", "Streams (any length)"],
  ["skip_rate", "Skip rate"], ["tracks", "Different tracks"], ["artists", "Different artists"], ["albums", "Different albums"],
];
const GRAINS: [Grain | "", string][] = [
  ["", "No time breakdown"], ["year", "By year"], ["quarter", "By quarter"], ["month", "By month"], ["week", "By week"],
  ["day", "By day"], ["hour", "By hour of day"], ["weekday", "By day of week"],
];
const SPLITS = [["", "None"], ["artist", "Artist"], ["track", "Track"], ["album", "Album"], ["show", "Podcast"],
  ["weekday", "Day of week"], ["hour", "Hour"], ["year", "Year"], ["country", "Country"], ["platform", "Device"],
  ["genre", "Genre"], ["decade", "Release decade"], ["release_year", "Release year"]];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export const EXAMPLES = [
  "monthly hours for my top 6 artists over the last 4 years",
  "top 10 songs this year",
  "when do I listen?",
  "how many different artists per year",
  "skip rate by month in the last 2 years",
  "top albums on weekends since 2024",
  "my top genres in 2023",
  "listening by release decade",
];

interface Turn { question: string; answer: Answer }

export function AskPage({ seed, onSeedUsed }: { seed: string | null; onSeedUsed: () => void }) {
  const [text, setText] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [heard, setHeard] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const current = turns.length ? turns[turns.length - 1].answer : null;

  const ask = async (q: string, fresh = false, spoken = false) => {
    if (!q.trim()) return;
    setHeard(spoken ? q : null);
    setBusy(true); setErr(null);
    try {
      const prev = fresh ? null : current?.spec ?? null;
      const a = await api.ask(q, prev);
      setTurns((t) => (fresh ? [] : t).concat({ question: q, answer: a }));
      setText("");
    } catch (e) { setErr(String(e)); } finally { setBusy(false); }
  };

  const edit = async (spec: Spec, label: string) => {
    setBusy(true); setErr(null);
    try {
      const a = await api.query(spec);
      setTurns((t) => t.concat({ question: label, answer: a }));
    } catch (e) { setErr(String(e)); } finally { setBusy(false); }
  };

  useEffect(() => { if (seed) { ask(seed, true); onSeedUsed(); } }, [seed]); // eslint-disable-line
  useEffect(() => { input.current?.focus(); }, []);

  return (
    <div className="ask" aria-busy={busy}>
      <h1 className="sr-only">Ask any question</h1>
      <form className="askbar" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <input ref={input} value={text} onChange={(e) => setText(e.target.value)} aria-label="Ask any question about your listening"
          placeholder={current ? "Ask a follow-up (“only weekends”, “as a percentage”, “add …”) or a new question" : "Ask any question about your listening"} />
        <VoiceButton disabled={busy} onPartial={setText} onText={(t) => { setText(t); ask(t, false, true); }} />
        <button disabled={busy || !text.trim()}>{busy ? <span className="spinner" aria-label="Working" /> : "Ask"}</button>
        {current && <button type="button" className="ghost" onClick={() => { setTurns([]); setText(""); }}>New question</button>}
      </form>
      {!current && (
        <div className="examples">
          <span>Try:</span>
          {EXAMPLES.map((q) => <button key={q} className="chip ex" onClick={() => ask(q, true)}>{q}</button>)}
        </div>
      )}
      {err && <div className="callout bad" role="alert">{err} <button className="chip" onClick={() => setErr(null)}>Dismiss</button></div>}
      {busy && !current && <div className="skel" style={{ height: 240 }} aria-hidden="true" />}
      <div className="sr-only" role="status" aria-live="polite">{busy ? "Working on your question" : current?.result ? "Answer ready" : ""}</div>
      {turns.length > 1 && (
        <ol className="trail" aria-label="Question history">
          {turns.map((t, i) => <li key={i} className={i === turns.length - 1 ? "on" : ""}>{t.question}</li>)}
        </ol>
      )}
      {heard && current && !busy && <p className="note heard">Heard: “{heard}”. If a word is wrong, type the question instead.</p>}
      {current && <div style={{ opacity: busy ? .55 : 1, transition: "opacity .15s" }}><AnswerView answer={current} question={turns[turns.length - 1].question} onEdit={edit} onSuggest={(s) => ask(s, true)} /></div>}
    </div>
  );
}

function AnswerView({ answer, question, onEdit, onSuggest }: { answer: Answer; question: string; onEdit: (s: Spec, label: string) => void; onSuggest: (s: string) => void }) {
  const [editing, setEditing] = useState(false);
  if (!answer.spec) {
    return (
      <div className="callout warn">
        {answer.error}
        {!!answer.suggestions?.length && <div className="sugg">{answer.suggestions.map((s) => <button type="button" key={s} className="chip" onClick={() => onSuggest(s)}>{s}</button>)}</div>}
      </div>
    );
  }
  const spec = answer.spec;
  const removeChip = (c: Chip) => {
    const s: Spec = structuredClone(spec);
    if (["artists", "exclude_artists", "tracks", "albums", "shows", "genres"].includes(c.field)) {
      (s as any)[c.field] = (s as any)[c.field].filter((v: string) => v !== c.value);
    } else if (c.field === "period") { s.date_from = s.date_to = s.period_label = null; }
    else if (c.field === "released") { s.released_from = s.released_to = null; }
    else if (c.field === "weekdays") s.weekdays = [];
    else if (c.field === "hours") s.hours = [];
    else if (c.field === "countries") s.countries = [];
    else if (["percent", "cumulative", "combine", "exclude_skipped"].includes(c.field)) (s as any)[c.field] = false;
    else if (c.field === "media") s.media = "music";
    else if (c.field === "time_grain") s.time_grain = null;
    else return;
    onEdit(s, `removed “${c.label}”`);
  };
  const removable = (c: Chip) => c.field !== "measure" && !(c.field === "period" && c.label === "all time") && c.field !== "top_n" && c.field !== "split_by";

  return (
    <section className="answer">
      <div className="understood">
        <span className="lbl">I understood:</span>
        <div className="chips">
          {answer.chips.map((c, i) => (
            <span key={i} className={`chip f-${c.field}`}>
              {c.label}
              {removable(c) && <button aria-label={`Remove ${c.label}`} onClick={() => removeChip(c)}>×</button>}
            </span>
          ))}
          <button type="button" className="chip edit" aria-expanded={editing} onClick={() => setEditing(!editing)}>{editing ? "Close editor" : "Edit…"}</button>
        </div>
      </div>
      {answer.ai_note && <div className="callout ai">{answer.ai_note}</div>}
      {answer.warning && <div className="callout warn">{answer.warning}
        {!!answer.suggestions?.length && <div className="sugg">Did you mean: {answer.suggestions.map((s) => <button key={s} className="chip" onClick={() => { const n = structuredClone(spec); n.artists = [...n.artists, s]; onEdit(n, `added ${s}`); }}>{s}</button>)}</div>}
      </div>}
      {editing && <SpecEditor spec={spec} onChange={(s) => onEdit(s, "edited the question")} />}
      {answer.error && <div className="callout bad">{answer.error}</div>}
      {answer.result && <ResultView r={answer.result} question={question} />}
    </section>
  );
}

/** Where a click on row i (or on a series) of an answer should go, if anywhere. */
export function pickTarget(r: Result, i: number, seriesName?: string): string | null {
  const e = r.entities?.[i];
  if (e?.kind === "artist") return href.artist(e.artist);
  if (e?.kind === "track") return href.track(e.artist, e.track);
  if (seriesName && r.spec.split_by === "artist" && r.series.includes(seriesName)) return href.artist(seriesName);
  if (r.series.length === 1 && r.spec.artists.length === 1) return href.artist(r.spec.artists[0]);
  return null;
}

export function ResultView({ r, question, compact = false }: { r: Result; question?: string; compact?: boolean }) {
  const [showSql, setShowSql] = useState(false);
  const [showTable, setShowTable] = useState(!compact);
  const download = () => {
    const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const csv = [r.columns.map(esc).join(","), ...r.rows.map((row) => row.map(esc).join(","))].join("\n");
    const a = document.createElement("a");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    a.href = url;
    a.download = "answer.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const digits = r.spec.measure === "plays" || r.spec.measure === "streams" ? 0 : 1;
  return (
    <div className="result">
      {r.rows.length === 0 && r.view !== "number" ? (
        <div className="card empty"><b>Nothing matches</b>No plays fit this question. Try a wider period or remove a filter chip above.</div>
      ) : r.view === "number" ? (
        <div className="hero"><div className="num">{fmt(r.total, digits)}</div><div className="unit">{r.measure_label}</div></div>
      ) : (
        <div className="card"><Chart result={r} onPick={(i, sn) => { const t = pickTarget(r, i, sn); if (t) go(t); }} height={r.view === "bar" && r.columns.length === 3 ? Math.max(240, r.rows.length * 30) : 400} /></div>
      )}
      {r.notes.map((n, i) => <p key={i} className="note">{n}</p>)}
      {r.view !== "number" && r.rows.length > 0 && showTable && (
        <div className="card table-wrap" tabIndex={0} aria-label="Answer table">
          <table>
            <thead><tr>{r.columns.map((c, j) => <th key={c} className={j > 0 && typeof r.rows[0]?.[j] === "number" ? "n" : ""}>{c}</th>)}</tr></thead>
            <tbody>{r.rows.map((row, i) => <tr key={i}>{row.map((v, j) => <td key={j} className={typeof v === "number" && j > 0 ? "n" : ""}>{j === 0 && r.spec.time_grain ? xLabel(v, r.spec.time_grain) : typeof v === "number" ? fmt(v, j === 0 ? 0 : digits) : v}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
      <div className="tools">
        {!compact && <SaveButton spec={r.spec} question={question ?? null} />}
        {compact && r.view !== "number" && <button className="ghost" aria-expanded={showTable} onClick={() => setShowTable(!showTable)}>{showTable ? "Hide" : "Show"} table</button>}
        <button className="ghost" onClick={download}>Download CSV</button>
        <button className="ghost" aria-expanded={showSql} onClick={() => setShowSql(!showSql)}>{showSql ? "Hide" : "Show"} how this was calculated</button>
      </div>
      {showSql && <pre className="sql">{r.sql}{"\n\n-- parameters: " + JSON.stringify(r.params)}</pre>}
    </div>
  );
}

function SpecEditor({ spec, onChange }: { spec: Spec; onChange: (s: Spec) => void }) {
  const [s, setS] = useState<Spec>(structuredClone(spec));
  const [q, setQ] = useState("");
  const [opts, setOpts] = useState<{ kind: string; name: string }[]>([]);
  useEffect(() => setS(structuredClone(spec)), [spec]);
  useEffect(() => {
    if (q.length < 2) { setOpts([]); return; }
    const t = setTimeout(() => api.entities(q).then(setOpts).catch(() => setOpts([])), 150);
    return () => clearTimeout(t);
  }, [q]);
  const set = (patch: Partial<Spec>) => setS({ ...s, ...patch });
  const inclusiveEnd = s.date_to ? new Date(new Date(s.date_to + "T00:00:00Z").getTime() - 864e5).toISOString().slice(0, 10) : "";
  return (
    <div className="editor card">
      <label>Measure <select value={s.measure} onChange={(e) => set({ measure: e.target.value as Measure })}>{MEASURES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label>Over time <select value={s.time_grain ?? ""} onChange={(e) => set({ time_grain: (e.target.value || null) as Grain | null })}>{GRAINS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label>Split by <select value={s.split_by ?? ""} onChange={(e) => set({ split_by: e.target.value || null })}>{SPLITS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label>Top <input type="number" min={1} max={500} value={s.top_n ?? ""} placeholder="all" onChange={(e) => set({ top_n: e.target.value ? +e.target.value : null })} /></label>
      <label>From <input type="date" value={s.date_from ?? ""} onChange={(e) => set({ date_from: e.target.value || null, period_label: null })} /></label>
      <label>To (inclusive) <input type="date" value={inclusiveEnd} onChange={(e) => set({ date_to: e.target.value ? new Date(new Date(e.target.value + "T00:00:00Z").getTime() + 864e5).toISOString().slice(0, 10) : null, period_label: null })} /></label>
      <fieldset><legend>Days</legend>{DAYS.map((d, i) => (
        <label key={d} className="tog"><input type="checkbox" checked={s.weekdays.includes(i + 1)} onChange={(e) => set({ weekdays: e.target.checked ? [...s.weekdays, i + 1] : s.weekdays.filter((x) => x !== i + 1) })} />{d}</label>))}
      </fieldset>
      <fieldset><legend>Artists</legend>
        {s.artists.map((a) => <span key={a} className="chip">{a}<button aria-label={`Remove ${a}`} onClick={() => set({ artists: s.artists.filter((x) => x !== a) })}>×</button></span>)}
        <span className="ac"><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Add an artist…" aria-label="Add an artist" />
          {opts.length > 0 && <ul>{opts.filter((o) => o.kind === "artist").map((o) => <li key={o.name}><button onClick={() => { set({ artists: [...s.artists, o.name] }); setQ(""); }}>{o.name}</button></li>)}</ul>}
        </span>
      </fieldset>
      <fieldset><legend>Options</legend>
        <label className="tog"><input type="checkbox" checked={s.percent} onChange={(e) => set({ percent: e.target.checked })} />As % of all listening</label>
        <label className="tog"><input type="checkbox" checked={s.cumulative} onChange={(e) => set({ cumulative: e.target.checked })} />Running total</label>
        <label className="tog"><input type="checkbox" checked={s.combine} onChange={(e) => set({ combine: e.target.checked })} />Add artists together</label>
        <label className="tog"><input type="checkbox" checked={s.exclude_skipped} onChange={(e) => set({ exclude_skipped: e.target.checked })} />Exclude skips</label>
        <label>Content <select value={s.media} onChange={(e) => set({ media: e.target.value as Spec["media"] })}><option value="music">Music</option><option value="podcast">Podcasts</option><option value="audiobook">Audiobooks</option><option value="all">Everything</option></select></label>
      </fieldset>
      <div className="row"><button onClick={() => onChange(s)}>Update answer</button></div>
    </div>
  );
}
