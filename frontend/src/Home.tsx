import { useEffect, useState } from "react";
import { api, fmt, fmtDate, type Answer } from "./api";
import { Chart } from "./Chart";
import { EXAMPLES } from "./Ask";
import { href } from "./nav";
import { PinnedAnswers } from "./Saved";
import { InsightCard, type Finding } from "./Insights";

type Range = { label: string; from: string | null; to: string | null };

function ranges(first: string, last: string): Range[] {
  const out: Range[] = [{ label: "All time", from: null, to: null }];
  const end = new Date(last + "T00:00:00Z");
  const yearAgo = new Date(end); yearAgo.setUTCFullYear(end.getUTCFullYear() - 1); yearAgo.setUTCDate(yearAgo.getUTCDate() + 1);
  const next = new Date(end); next.setUTCDate(end.getUTCDate() + 1);
  out.push({ label: "Last 12 months", from: yearAgo.toISOString().slice(0, 10), to: next.toISOString().slice(0, 10) });
  for (let y = +last.slice(0, 4); y >= +first.slice(0, 4); y--) out.push({ label: String(y), from: `${y}-01-01`, to: `${y + 1}-01-01` });
  return out;
}

export function Home({ onAsk, onImport }: { onAsk: (q: string) => void; onImport: () => void }) {
  const [d, setD] = useState<any>(null);
  const [heat, setHeat] = useState<Answer | null>(null);
  const [trend, setTrend] = useState<Answer | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [range, setRange] = useState<Range>({ label: "All time", from: null, to: null });
  const [allRanges, setAllRanges] = useState<Range[]>([]);

  useEffect(() => {
    api.dashboard(range.from, range.to).then((x) => {
      setD(x);
      if (!x.empty) {
        if (!allRanges.length) setAllRanges(ranges(x.coverage.first_day, x.coverage.last_day));
        const period = range.from ? { date_from: range.from, date_to: range.to } : {};
        const base = { measure: "hours", split_by: null, top_n: null, artists: [], exclude_artists: [], tracks: [], albums: [],
          shows: [], date_from: null, date_to: null, period_label: null, weekdays: [], hours: [], countries: [], media: "music",
          exclude_skipped: false, combine: false, percent: false, cumulative: false } as any;
        const days = range.from ? (new Date(range.to!).getTime() - new Date(range.from).getTime()) / 864e5 : 9999;
        api.query({ ...base, ...period, time_grain: "hour", split_by: "weekday" }).then(setHeat).catch(() => {});
        api.query({ ...base, ...period, time_grain: days <= 400 ? "week" : "month" }).then(setTrend).catch(() => {});
      }
    }).catch((e) => setErr(String(e)));
  }, [range]); // eslint-disable-line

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
        <span className="muted">{fmtDate(d.range.from)} – {fmtDate(d.range.to)} · times in {d.coverage.timezone}</span>
        <label className="rangebar">Period
          <select value={range.label} onChange={(e) => setRange(allRanges.find((r) => r.label === e.target.value)!)}>
            {allRanges.map((r) => <option key={r.label}>{r.label}</option>)}
          </select>
        </label>
      </header>
      <div className="tiles">{tiles.map(([l, v]) => <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}</div>
      <div className="tiles small">{small.map(([l, v]) => <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}</div>

      <div className="grid2">
        <div className="card">
          <h2>Hours of music per {trend?.result?.spec.time_grain === "week" ? "week" : "month"}</h2>
          {trend?.result ? <Chart result={trend.result} height={280} /> : <div className="skel" style={{ height: 280 }} />}
        </div>
        <TopList title="Top artists" rows={d.top_artists} link={(r) => href.artist(r.name)} />
      </div>
      <LatestFindings />
      <div className="grid2">
        <TopList title="Top tracks" rows={d.top_tracks} link={(r) => href.track(r.artist, r.track)} />
        <TopList title="Top albums" rows={d.top_albums} link={(r) => href.album(r.artist, r.name.split(" — ")[0])} />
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
      <PinnedAnswers />
      <div className="card">
        <h2>Ask something</h2>
        <div className="examples">{EXAMPLES.map((q) => <button key={q} className="chip ex" onClick={() => onAsk(q)}>{q}</button>)}</div>
      </div>
    </div>
  );
}

function TopList({ title, rows, link }: { title: string; rows: any[]; link?: (r: any) => string }) {
  return (
    <div className="card">
      <h2>{title}</h2>
      <table className="toplist">
        <thead><tr><th>#</th><th>Name</th><th className="n">Hours</th><th className="n">Plays</th></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.name}>
              <td className="n muted">{i + 1}</td>
              <td>{link ? <a href={link(r)}>{r.name}</a> : r.name}</td>
              <td className="n">{fmt(r.hours)}</td><td className="n">{fmt(r.plays)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LatestFindings() {
  const [items, setItems] = useState<Finding[] | null>(null);
  useEffect(() => { api.insights(null).then((d) => setItems(d.items ?? [])).catch(() => setItems([])); }, []);
  if (!items || items.length === 0) return null;
  return (
    <div className="card">
      <h2>Latest findings <a className="more" href={href.insights()}>All {items.length} insights</a></h2>
      <div className="findings three">{items.slice(0, 3).map((f) => <InsightCard key={f.id} f={f} compact />)}</div>
    </div>
  );
}
