import { useEffect, useState } from "react";
import { api, fmt, fmtDate } from "./api";

export function Library({ onChanged }: { onChanged: () => void }) {
  const [q, setQ] = useState<any>(null);
  const [report, setReport] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const [tz, setTz] = useState("");

  const load = () => api.quality().then((x) => { setQ(x); setTz(x.timezone ?? "Europe/London"); }).catch((e) => setErr(String(e)));
  useEffect(() => { load(); }, []);

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true); setErr(null); setReport(null);
    try { setReport(await api.importFiles(files)); await load(); onChanged(); }
    catch (e) { setErr(String(e)); } finally { setBusy(false); }
  };

  return (
    <div className="library">
      <header className="pagehead"><h1>Data Library</h1><span className="muted">Your files are read on this PC only. IP addresses are dropped at import.</span></header>
      <label className={`drop card ${drag ? "on" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files); }}>
        <input type="file" multiple accept=".zip,.json" className="sr-only" onChange={(e) => upload(e.target.files)} />
        <b>{busy ? <><span className="spinner" /> Importing… large exports can take a minute</> : "Drop your Spotify export here, or click to choose"}</b>
        <span className="muted">The zip as Spotify sent it, or the Streaming_History_Audio_*.json files. Importing the same files twice changes nothing.</span>
      </label>
      {err && <div className="callout bad" role="alert">{err}</div>}
      {report && (
        <div role="status" className={`callout ${report.status === "ok" ? "good" : "warn"}`}>
          {report.status === "ok" && <>Imported <b>{fmt(report.rows_accepted)}</b> plays from {report.files.filter((f: any) => f.kind !== "skipped").length} files. {fmt(report.rows_duplicate)} duplicates skipped, {fmt(report.rows_rejected)} rows rejected.</>}
          {report.warnings.map((w: string) => <div key={w}>{w}</div>)}
        </div>
      )}
      {!q && !err && <div className="skel" style={{ height: 160 }} aria-busy="true" />}
      {q && q.empty && <div className="card empty"><b>No data yet</b>Import your export above, or the sample data, to see your library.</div>}
      {q && !q.empty && (
        <>
          <div className="tiles small">
            <div className="tile"><div className="v">{fmt(q.rows)}</div><div className="l">rows stored</div></div>
            <div className="tile"><div className="v">{fmtDate(q.coverage.first_day)}</div><div className="l">first play</div></div>
            <div className="tile"><div className="v">{fmtDate(q.coverage.last_day)}</div><div className="l">last play</div></div>
            <div className="tile"><div className="v">{fmt(q.coverage.active_days)} / {fmt(q.coverage.days)}</div><div className="l">days with listening</div></div>
          </div>
          <div className="grid2">
            <div className="card"><h2>What's in it</h2>
              <table><thead><tr><th>Type</th><th className="n">Rows</th><th className="n">Hours</th></tr></thead>
                <tbody>{q.by_media.map((m: any) => <tr key={m.media}><td>{m.media}</td><td className="n">{fmt(m.rows)}</td><td className="n">{fmt(m.hours)}</td></tr>)}</tbody></table>
              <p className="note">{fmt(q.short_streams)} streams are under 30 seconds. They count towards hours but not plays.</p>
            </div>
            <div className="card"><h2>Gaps (3+ days with no listening)</h2>
              {q.gaps.length === 0 ? <p className="muted">None.</p> :
                <table><thead><tr><th>From</th><th>To</th><th className="n">Days</th></tr></thead>
                  <tbody>{q.gaps.map((g: any) => <tr key={g.gap_from}><td>{fmtDate(g.gap_from)}</td><td>{fmtDate(g.gap_to)}</td><td className="n">{g.days}</td></tr>)}</tbody></table>}
            </div>
          </div>
          <div className="grid2">
            <div className="card"><h2>Per year</h2>
              <table><thead><tr><th>Year</th><th className="n">Rows</th><th className="n">Hours</th><th className="n">Active days</th></tr></thead>
                <tbody>{q.per_year.map((y: any) => <tr key={y.year}><td>{y.year}</td><td className="n">{fmt(y.rows)}</td><td className="n">{fmt(y.hours)}</td><td className="n">{fmt(y.active_days)}</td></tr>)}</tbody></table>
            </div>
            <div className="card"><h2>Imports</h2>
              <table><thead><tr><th>When</th><th>Source</th><th className="n">Accepted</th><th className="n">Dupes</th><th className="n">Rejected</th></tr></thead>
                <tbody>{q.imports.map((i: any) => <tr key={i.id}><td>{new Date(i.imported_at).toLocaleString("en-GB")}</td><td>{i.source_name}</td><td className="n">{fmt(i.rows_accepted)}</td><td className="n">{fmt(i.rows_duplicate)}</td><td className="n">{fmt(i.rows_rejected)}</td></tr>)}</tbody></table>
              {q.rejected.length > 0 && <p className="note">Rejected: {q.rejected.map((r: any) => `${r.reason} (${r.n})`).join(", ")}</p>}
            </div>
          </div>
          <div className="card"><h2>Settings and definitions</h2>
            <form className="row" onSubmit={async (e) => { e.preventDefault(); try { await api.setTimezone(tz); await load(); onChanged(); } catch (x) { setErr(String(x)); } }}>
              <label>Time zone <input value={tz} onChange={(e) => setTz(e.target.value)} /></label><button>Save</button>
            </form>
            <dl className="defs">{Object.entries(q.definitions).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v as string}</dd></div>)}</dl>
          </div>
        </>
      )}
    </div>
  );
}
