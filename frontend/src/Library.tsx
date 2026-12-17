import { VoiceSetup } from "./Voice";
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
      {q && !q.empty && <MusicData />}
      <div className="card"><VoiceSetup /></div>
      <Backups onChanged={async () => { await load(); onChanged(); }} />
    </div>
  );
}

const dur = (s: number) => s < 90 ? `${Math.round(s)} seconds` : s < 5400 ? `${Math.round(s / 60)} minutes` : `${fmt(s / 3600, 1)} hours`;

function MusicData() {
  const [st, setSt] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => api.musicData().then(setSt).catch((e) => setErr(String(e)));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!st?.running) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [st?.running]);
  const act = (fn: () => Promise<any>) => { setErr(null); fn().then(setSt).catch((e) => setErr(String(e).replace(/^Error: /, ""))); };
  if (!st) return null;
  const c = st.coverage, job = st.job, left = st.pending.artists + st.pending.albums;
  return (
    <div className="card">
      <h2>Genres and release years (optional)</h2>
      <p className="note">Spotify's export has no genres or release dates. The app can look them up in <a href="https://musicbrainz.org" target="_blank" rel="noreferrer">MusicBrainz</a>,
        a free, open music database. Only artist and album names are sent, never your listening. MusicBrainz allows one
        request a second, so this runs in the background, most-listened first, and everything is saved on this PC: it never asks
        twice. Then you can ask things like “my top genres in 2023” or “listening by release decade”.</p>
      <div className="tiles small">
        <div className="tile"><div className="v">{fmt(c.genre_pct, 0)}%</div><div className="l">of listening has genres ({fmt(c.artists_with_genres)} of {fmt(c.artists)} artists)</div></div>
        <div className="tile"><div className="v">{fmt(c.year_pct, 0)}%</div><div className="l">has a release year ({fmt(c.albums_with_year)} of {fmt(c.albums)} albums)</div></div>
        <div className="tile"><div className="v">{fmt(left)}</div><div className="l">names still to look up{left && !st.running ? ` (about ${dur(st.estimate_seconds)})` : ""}</div></div>
      </div>
      {st.running && (
        <div className="callout good" role="status"><span className="spinner" /> Looking up {fmt(job.done)} of {fmt(job.todo)}
          {job.current ? <>: <i>{job.current}</i></> : ""}{job.eta_seconds != null ? `. About ${dur(job.eta_seconds)} left.` : "."}
          {" "}You can keep using the app; answers fill in as it goes.</div>
      )}
      {!st.running && job.message && <div className={`callout ${job.state === "failed" ? "bad" : "warn"}`}>{job.message}</div>}
      {err && <div className="callout bad" role="alert">{err}</div>}
      <div className="row">
        {st.running
          ? <button onClick={() => act(api.musicStop)} disabled={job.state === "stopping"}>{job.state === "stopping" ? "Stopping…" : "Stop"}</button>
          : <>
              <button disabled={!left} onClick={() => act(() => api.musicStart())}>{c.looked_up_any ? "Look up the rest" : "Look up"}</button>
              {left > 200 && <button className="ghost" onClick={() => act(() => api.musicStart(200))}>Just my top 200</button>}
              {c.looked_up_any && <button className="ghost" onClick={() => {
                if (confirm("Forget every genre and release year looked up so far? Looking them up again takes as long as the first time.")) act(api.musicClear);
              }}>Clear</button>}
            </>}
      </div>
      <p className="note">Each artist gets their top {st.genres_per_artist} MusicBrainz genres (by votes); a play counts for each, so genre shares add
        up to more than 100%. The release year is the album's first release. Names are only matched when they agree exactly
        (ignoring case, accents and words like “Deluxe Edition”), so some stay unknown rather than risk a wrong match.</p>
    </div>
  );
}

function Backups({ onChanged }: { onChanged: () => Promise<void> }) {
  const [list, setList] = useState<{ folder: string; backups: any[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "good" | "bad"; text: string } | null>(null);
  const load = () => api.backups().then(setList).catch((e) => setMsg({ kind: "bad", text: String(e) }));
  useEffect(() => { load(); }, []);
  const act = async (fn: () => Promise<any>, ok: (r: any) => string) => {
    setBusy(true); setMsg(null);
    try { const r = await fn(); setMsg({ kind: "good", text: ok(r) }); await load(); }
    catch (e) { setMsg({ kind: "bad", text: String(e).replace(/^Error: /, "") }); } finally { setBusy(false); }
  };
  const restoreText = (r: any) => `Restored ${fmt(r.restored.plays)} plays and ${fmt(r.restored.saved_questions ?? 0)} saved questions.` +
    (r.safety_backup ? ` Your library as it was just before is kept as ${r.safety_backup}.` : "");
  const restore = (name: string) => {
    if (!confirm("Replace your whole library with this backup? Your current library is backed up automatically first.")) return;
    act(async () => { const r = await api.restoreNamed(name); await onChanged(); return r; }, restoreText);
  };
  return (
    <div className="card">
      <h2>Backup and restore</h2>
      <p className="note">A backup holds everything: plays, imports, settings and saved questions, as one zip of Parquet files.
        Backups are kept in <code>{list?.folder ?? "…"}</code>. Copy them somewhere safe (another drive or cloud folder).</p>
      <div className="row" style={{ marginBottom: ".75rem" }}>
        <button disabled={busy} onClick={() => act(api.createBackup, (r) => `Backup made: ${r.name} (${fmt(r.counts.plays)} plays).`)}>Back up now</button>
        <label className="ghost-btn">
          <input type="file" accept=".zip" className="sr-only" disabled={busy} onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f && confirm(`Replace your whole library with ${f.name}? Your current library is backed up automatically first.`))
              act(async () => { const r = await api.restoreUpload(f); await onChanged(); return r; }, restoreText);
          }} />
          <span className="ghost-btn-inner">Restore from a file…</span>
        </label>
      </div>
      {msg && <div className={`callout ${msg.kind}`} role="status">{msg.text}</div>}
      {list && list.backups.length > 0 && (
        <table className="backup-list"><thead><tr><th>Backup</th><th className="n">Plays</th><th className="n">Saved</th><th className="n">Size</th><th></th></tr></thead>
          <tbody>{list.backups.map((b) => (
            <tr key={b.name}>
              <td>{new Date(b.created_at).toLocaleString("en-GB")}{b.name.includes("-before-") && <span className="muted"> (automatic)</span>}</td>
              <td className="n">{fmt(b.counts?.plays)}</td><td className="n">{fmt(b.counts?.saved_questions ?? 0)}</td>
              <td className="n">{(b.size / 1048576).toFixed(1)} MB</td>
              <td><div className="row"><a href={`/api/backups/${encodeURIComponent(b.name)}`} download>Download</a>
                <button className="ghost" disabled={busy} onClick={() => restore(b.name)}>Restore</button></div></td>
            </tr>))}</tbody></table>
      )}
    </div>
  );
}
