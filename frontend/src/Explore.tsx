import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import { api, fmt, fmtDate } from "./api";
import { href } from "./nav";

function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [d, setD] = useState<T | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setD(null); setErr(null);
    fn().then(setD).catch((e) => setErr(String(e).replace(/^Error: /, "")));
  }, deps); // eslint-disable-line
  return { d, err };
}

const iso = (d: Date) => d.toISOString().slice(0, 10);
const addDays = (s: string, n: number) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
const addMonths = (s: string, n: number) => { const d = new Date(s + "T00:00:00Z"); d.setUTCMonth(d.getUTCMonth() + n); return iso(d); };

type Period = { label: string; from: string | null; to: string | null };

function periods(first: string, last: string): Period[] {
  const next = addDays(last, 1);
  const out: Period[] = [
    { label: "All time", from: null, to: null },
    { label: "Last 4 weeks", from: addDays(next, -28), to: next },
    { label: "Last 6 months", from: addMonths(next, -6), to: next },
    { label: "Last 12 months", from: addMonths(next, -12), to: next },
  ];
  for (let y = +last.slice(0, 4); y >= +first.slice(0, 4); y--) out.push({ label: String(y), from: `${y}-01-01`, to: `${y + 1}-01-01` });
  return out;
}

const Err = ({ msg }: { msg: string }) => <div className="callout warn" role="alert">{msg} <a href={href.home()}>Back to My Music</a></div>;
const Loading = () => <div aria-busy="true"><div className="skel" style={{ height: 300 }} /></div>;

function Change({ r }: { r: any }) {
  if (r.is_new) return <span className="chg new">New</span>;
  if (r.change == null) return <span className="muted">–</span>;
  if (r.change === 0) return <span className="muted">=</span>;
  return <span className={`chg ${r.change > 0 ? "up" : "down"}`}>{r.change > 0 ? "▲" : "▼"} {Math.abs(r.change)}</span>;
}

export function TopPage({ kind }: { kind: string }) {
  const [period, setPeriod] = useState<Period>({ label: "All time", from: null, to: null });
  const [list, setList] = useState<Period[]>([]);
  const [sort, setSort] = useState("plays");
  const [custom, setCustom] = useState<{ from: string; to: string }>({ from: "", to: "" });
  const { d: status } = useLoad(() => api.status(), []);
  useEffect(() => { if (status?.first_day) setList(periods(status.first_day, status.last_day)); }, [status]);
  const { d, err } = useLoad(() => api.top(kind, period.from, period.to, sort), [kind, period, sort]);
  const link = (r: any) => kind === "artist" ? href.artist(r.name) : kind === "track" ? href.track(r.artist, r.track)
    : href.album(r.artist, r.name.split(" — ")[0]);
  const useCustom = () => {
    if (custom.from && custom.to && custom.from <= custom.to)
      setPeriod({ label: "Custom", from: custom.from, to: addDays(custom.to, 1) });
  };
  return (
    <div>
      <header className="pagehead"><h1>Top charts</h1>
        <nav className="tabs" aria-label="Chart type">
          {["artist", "track", "album"].map((k) => <a key={k} href={href.top(k)} className={`chip ${k === kind ? "on" : ""}`} aria-current={k === kind ? "page" : undefined}>{k === "artist" ? "Artists" : k === "track" ? "Songs" : "Albums"}</a>)}
        </nav>
      </header>
      <div className="card controls">
        <label>Period <select value={period.label} onChange={(e) => { const p = list.find((x) => x.label === e.target.value); if (p) setPeriod(p); }}>
          {period.label === "Custom" && <option>Custom</option>}
          {list.map((p) => <option key={p.label}>{p.label}</option>)}</select></label>
        <label>Rank by <select value={sort} onChange={(e) => setSort(e.target.value)}><option value="plays">Plays</option><option value="hours">Hours</option></select></label>
        <label>From <input type="date" value={custom.from} onChange={(e) => setCustom({ ...custom, from: e.target.value })} /></label>
        <label>To <input type="date" value={custom.to} onChange={(e) => setCustom({ ...custom, to: e.target.value })} /></label>
        <button className="ghost" onClick={useCustom} disabled={!custom.from || !custom.to || custom.from > custom.to}>Apply dates</button>
      </div>
      {err && <Err msg={err} />}
      {!d && !err && <Loading />}
      {d && (
        <div className="card">
          <p className="muted">{fmtDate(d.range.from)} – {fmtDate(d.range.to)} · {fmt(d.total_items)} different {kind}s
            {d.previous ? ` · movement against ${fmtDate(d.previous.from)} – ${fmtDate(d.previous.to)}` : ""}</p>
          <div className="table-wrap tall" tabIndex={0} aria-label="Top chart">
            <table className="toplist">
              <thead><tr><th>#</th><th>Name</th>{d.previous && <th>Move</th>}<th className="n">Plays</th><th className="n">Hours</th><th>First heard</th></tr></thead>
              <tbody>{d.rows.map((r: any) => (
                <tr key={r.name}><td className="n muted">{r.rank}</td><td><a href={link(r)}>{r.name}</a></td>
                  {d.previous && <td><Change r={r} /></td>}
                  <td className="n">{fmt(r.plays)}</td><td className="n">{fmt(r.hours)}</td><td>{r.first_heard ? fmtDate(r.first_heard) : ""}</td></tr>))}</tbody>
            </table>
          </div>
          <p className="note">{d.definitions.change} {d.definitions.ties}</p>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- calendar (Last.fm-style daily grid)

function Calendar({ year, days }: { year: number; days: { day: string; hours: number; plays: number }[] }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!el.current) return;
    const chart = echarts.init(el.current, undefined, { renderer: "svg" });
    const sorted = days.map((x) => x.hours).sort((a, b) => a - b);
    const pick = (q: number) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] ?? 0;
    const min = pick(0.05), max = Math.max(pick(0.95), min + 0.1);   // percentiles keep one huge day from washing out the rest
    chart.setOption({
      backgroundColor: "transparent", textStyle: { color: "#efefef" },
      tooltip: { backgroundColor: "#262626", borderColor: "#2c2c2c", textStyle: { color: "#efefef" },
        formatter: (p: any) => `${p.value[0]}<br/>${fmt(p.value[1])} hours · ${fmt(p.value[2])} plays` },
      visualMap: { min, max, show: false, inRange: { color: ["#1757ac", "#2370cd", "#338ced", "#6aabf1", "#cce3fd"] } },
      calendar: { range: String(year), cellSize: ["auto", 14], top: 28, left: 34, right: 10,
        itemStyle: { color: "#262626", borderColor: "#191919", borderWidth: 2 }, splitLine: { show: false },
        dayLabel: { color: "#9c9c9c", firstDay: 1 }, monthLabel: { color: "#9c9c9c" }, yearLabel: { show: false } },
      series: [{ type: "heatmap", coordinateSystem: "calendar", data: days.map((x) => [x.day, x.hours, x.plays]) }],
    });
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(el.current);
    return () => { ro.disconnect(); chart.dispose(); };
  }, [year, days]);
  return <div ref={el} style={{ width: "100%", height: 190 }} role="img"
    aria-label={`Calendar of hours listened each day in ${year}; ${days.length} days had music.`} />;
}

const mins = (m: number | null) => (m == null ? "–" : m >= 90 ? `${fmt(m / 60)} h` : `${fmt(m, 0)} min`);

export function HabitsPage() {
  const { d: h, err } = useLoad(() => api.habits(), []);
  const { d: disc } = useLoad(() => api.discovery(), []);
  const { d: st } = useLoad(() => api.status(), []);
  const [year, setYear] = useState<number | null>(null);
  useEffect(() => { if (st?.last_day && year == null) setYear(+st.last_day.slice(0, 4)); }, [st]); // eslint-disable-line
  const { d: act } = useLoad(() => (year ? api.activity(year) : Promise.resolve(null)), [year]);
  if (err) return <Err msg={err} />;
  if (!h) return <Loading />;
  const s = h.streaks, ss = h.sessions, m = h.modes;
  const tiles: [string, string][] = [
    ["Current streak", s.current ? `${s.current.days} days` : "None"],
    ["Longest streak", s.longest ? `${s.longest.days} days` : "–"],
    ["Listening sessions", fmt(ss.sessions)],
    ["Average session", mins(ss.avg_minutes)],
  ];
  const maxNew = Math.max(1, ...(disc?.new_artists_by_month ?? []).map((x: any) => x.artists));
  return (
    <div>
      <header className="pagehead"><h1>Habits and discovery</h1>
        <span className="muted">{fmtDate(h.range.from)} – {fmtDate(h.range.to)}</span></header>
      <div className="tiles">{tiles.map(([l, v]) => <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}</div>
      <div className="card">
        <h2>Every day you listened{year ? `, ${year}` : ""}</h2>
        {act?.years_available && <label className="rangebar" style={{ marginBottom: ".5rem" }}>Year
          <select value={year ?? ""} onChange={(e) => setYear(+e.target.value)}>{act.years_available.map((y: number) => <option key={y}>{y}</option>)}</select></label>}
        {act ? <Calendar year={act.year} days={act.days} /> : <div className="skel" style={{ height: 190 }} />}
        <p className="note">Brighter squares are days with more hours of music; empty squares are days without any. The colour scale runs from your 5th to your 95th percentile day, so one huge day does not wash out the rest.</p>
      </div>
      <div className="grid2">
        <div className="card">
          <h2>Streaks and sessions</h2>
          <dl className="facts">
            {[
              ["Longest streak", s.longest ? `${s.longest.days} days, ${fmtDate(s.longest.start)} – ${fmtDate(s.longest.end)}` : "–"],
              ["Current streak", s.current ? `${s.current.days} days up to ${fmtDate(s.as_of)}` : `Ended before ${fmtDate(s.as_of)}`],
              ["Longest session", ss.longest ? `${mins(ss.longest.minutes)}, ${ss.longest.streams} streams, ${new Date(ss.longest.start).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}` : "–"],
              ["Streams per session", `${fmt(ss.avg_streams)} on average`],
              ["Played to the end", `${fmt(m.finished_pct)}%`], ["Skipped", `${fmt(m.skip_pct)}%`],
              ["On shuffle", `${fmt(m.shuffle_pct)}%`], ["Offline", `${fmt(m.offline_pct)}%`],
            ].map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
          </dl>
          <p className="note">{h.definitions.session} {h.definitions.streak}</p>
        </div>
        <div className="card">
          <h2>Where you listen</h2>
          <table><thead><tr><th>Device</th><th className="n">Hours</th><th className="n">Plays</th></tr></thead>
            <tbody>{h.platforms.map((p: any) => <tr key={p.platform}><td>{p.platform}</td><td className="n">{fmt(p.hours)}</td><td className="n">{fmt(p.plays)}</td></tr>)}</tbody></table>
          <p className="note">{h.definitions.platform}</p>
        </div>
      </div>
      {disc && (
        <div className="grid2">
          <div className="card">
            <h2>New artists per month</h2>
            <div className="bars" role="img" aria-label="New artists per month">
              {disc.new_artists_by_month.slice(1).map((x: any) => (
                <div key={x.month} className="bar" title={`${new Date(x.month).toLocaleDateString("en-GB", { month: "short", year: "numeric" })}: ${x.artists}`}
                  style={{ height: `${Math.max(2, 100 * x.artists / maxNew)}%` }} />
              ))}
            </div>
            <div className="axis"><span>{disc.new_artists_by_month[1] && new Date(disc.new_artists_by_month[1].month).toLocaleDateString("en-GB", { month: "short", year: "numeric" })}</span>
              <span>{new Date(disc.new_artists_by_month[disc.new_artists_by_month.length - 1].month).toLocaleDateString("en-GB", { month: "short", year: "numeric" })}</span></div>
            <p className="note">{disc.definitions.new}</p>
          </div>
          <div className="card">
            <h2>Blasts from the past</h2>
            <table><thead><tr><th>Artist</th><th className="n">Hours</th><th>Last played</th></tr></thead>
              <tbody>{disc.dormant.map((x: any) => <tr key={x.name}><td><a href={href.artist(x.name)}>{x.name}</a></td>
                <td className="n">{fmt(x.hours)}</td><td>{fmtDate(x.last_played)}</td></tr>)}</tbody></table>
            <p className="note">{disc.definitions.dormant}</p>
          </div>
        </div>
      )}
    </div>
  );
}

export function HistoryPage() {
  const [q, setQ] = useState("");
  const [applied, setApplied] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const { d, err } = useLoad(() => api.history(applied, from || null, to ? addDays(to, 1) : null, offset), [applied, from, to, offset]);
  const when = (s: string) => new Date(s).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  const len = (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.floor((ms % 60000) / 1000)).padStart(2, "0")}`;
  return (
    <div>
      <header className="pagehead"><h1>Play history</h1><span className="muted">Every stream, newest first</span></header>
      <form className="card controls" onSubmit={(e) => { e.preventDefault(); setOffset(0); setApplied(q); }}>
        <label>Search <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="song, artist or album" /></label>
        <label>From <input type="date" value={from} onChange={(e) => { setOffset(0); setFrom(e.target.value); }} /></label>
        <label>To <input type="date" value={to} onChange={(e) => { setOffset(0); setTo(e.target.value); }} /></label>
        <button type="submit">Search</button>
      </form>
      {err && <Err msg={err} />}
      {!d && !err && <Loading />}
      {d && (
        <div className="card">
          <p className="muted">{fmt(d.total)} streams{d.total ? ` · showing ${d.offset + 1}–${d.offset + d.rows.length}` : ""}</p>
          <div className="table-wrap tall" tabIndex={0} aria-label="Play history">
            <table><thead><tr><th>When</th><th>Song</th><th>Artist</th><th>Album</th><th className="n">Played</th><th>How it ended</th></tr></thead>
              <tbody>{d.rows.map((r: any, i: number) => (
                <tr key={i}><td>{when(r.ts_local)}</td><td><a href={href.track(r.artist, r.track)}>{r.track}</a></td>
                  <td><a href={href.artist(r.artist)}>{r.artist}</a></td><td>{r.album}</td><td className="n">{len(r.ms_played)}</td>
                  <td>{r.skipped ? "Skipped" : r.reason_end === "trackdone" ? "Finished" : r.reason_end ?? ""}</td></tr>))}</tbody></table>
          </div>
          <div className="pager">
            <button className="ghost" disabled={d.offset === 0} onClick={() => setOffset(Math.max(0, d.offset - d.limit))}>Newer</button>
            <button className="ghost" disabled={d.offset + d.limit >= d.total} onClick={() => setOffset(d.offset + d.limit)}>Older</button>
          </div>
          <p className="note">Times are when each stream started, in your chosen time zone.</p>
        </div>
      )}
    </div>
  );
}
