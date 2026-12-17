import { useEffect, useState } from "react";
import { api, fmt, fmtDate, type Answer } from "./api";
import { Chart } from "./Chart";
import { EXAMPLES } from "./Ask";

export function Home({ onAsk, onImport }: { onAsk: (q: string) => void; onImport: () => void }) {
  const [d, setD] = useState<any>(null);
  const [heat, setHeat] = useState<Answer | null>(null);
  const [trend, setTrend] = useState<Answer | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.dashboard().then((x) => {
      setD(x);
      if (!x.empty) {
        api.ask("when do I listen?", null).then(setHeat).catch(() => {});
        api.ask("hours by month", null).then(setTrend).catch(() => {});
      }
    }).catch((e) => setErr(String(e)));
  }, []);

  if (err) return (
    <div className="callout bad" role="alert">
      <b>Can't reach the app's local service.</b> Make sure the start script window is still open, then
      <button className="chip" style={{ marginLeft: ".5rem" }} onClick={() => location.reload()}>Try again</button>
      <div className="note">{err}</div>
    </div>
  );
  if (!d) return (
    <div aria-busy="true" aria-label="Loading your music">
      <div className="tiles">{[0, 1, 2, 3].map((i) => <div key={i} className="skel" style={{ height: 88 }} />)}</div>
      <div className="skel" style={{ height: 300 }} />
    </div>
  );
  if (d.empty) {
    return (
      <div className="welcome card">
        <h1>Welcome</h1>
        <p>Import your Spotify <b>Extended streaming history</b> to get started. Everything stays on this PC.</p>
        <ol>
          <li>On Spotify's website go to Account → Privacy settings → Download your data.</li>
          <li>Tick <b>Extended streaming history</b> and request it (Spotify can take up to 30 days).</li>
          <li>When the email arrives, download the zip and drop it into the Data Library.</li>
        </ol>
        <button onClick={onImport}>Go to Data Library</button>
        <p className="note">No export yet? You can still try the app: the README explains how to load the made-up sample data.</p>
      </div>
    );
  }
  const h = d.headline;
  const tiles = [
    ["Hours of music", fmt(h.hours, 0)], ["Plays (30s+)", fmt(h.plays)], ["Different tracks", fmt(h.tracks)],
    ["Different artists", fmt(h.artists)],
  ];
  const small = [
    ["Active days", `${fmt(h.active_days)} of ${fmt(h.days_in_range)}`],
    ["Hours per active day", fmt(h.hours_per_active_day, 2)], ["Albums", fmt(h.albums)], ["Skip rate", `${fmt(h.skip_rate)}%`],
  ];
  return (
    <div className="home">
      <header className="pagehead">
        <h1>My Music</h1>
        <span className="muted">{fmtDate(d.coverage.first_day)} – {fmtDate(d.coverage.last_day)} · times in {d.coverage.timezone}</span>
      </header>
      <div className="tiles">{tiles.map(([l, v]) => <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}</div>
      <div className="tiles small">{small.map(([l, v]) => <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}</div>

      <div className="grid2">
        <div className="card">
          <h2>Hours of music per month</h2>
          {trend?.result ? <Chart result={trend.result} height={280} /> : <div className="skel" style={{ height: 280 }} />}
        </div>
        <TopList title="Top artists" rows={d.top_artists} onPick={(n) => onAsk(`"${n}" monthly hours`)} />
      </div>
      <div className="grid2">
        <TopList title="Top tracks" rows={d.top_tracks} />
        <TopList title="Top albums" rows={d.top_albums} />
      </div>
      <div className="grid2">
        <div className="card">
          <h2>When you listen</h2>
          {heat?.result ? <Chart result={heat.result} height={300} /> : <div className="skel" style={{ height: 300 }} />}
        </div>
        <div className="card">
          <h2>Records and finds</h2>
          {d.insights.map((x: any) => (
            <div key={x.title} className="insight">
              <div className="t">{x.title}</div><div>{x.text}</div>
              <div className="ev">How: {x.evidence}</div>
            </div>
          ))}
        </div>
      </div>
      <div className="card">
        <h2>Ask something</h2>
        <div className="examples">{EXAMPLES.map((q) => <button key={q} className="chip ex" onClick={() => onAsk(q)}>{q}</button>)}</div>
      </div>
    </div>
  );
}

function TopList({ title, rows, onPick }: { title: string; rows: any[]; onPick?: (n: string) => void }) {
  return (
    <div className="card">
      <h2>{title}</h2>
      <table className="toplist">
        <thead><tr><th>#</th><th>Name</th><th className="n">Hours</th><th className="n">Plays</th></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.name}>
              <td className="n muted">{i + 1}</td>
              <td>{onPick ? <button className="link" onClick={() => onPick(r.name)}>{r.name}</button> : r.name}</td>
              <td className="n">{fmt(r.hours)}</td><td className="n">{fmt(r.plays)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
