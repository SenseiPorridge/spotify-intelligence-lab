import { useEffect, useState } from "react";
import { api, fmt, fmtDate } from "./api";
import { Chart } from "./Chart";
import { href } from "./nav";

const dt = (s: string | null) => (s ? new Date(s).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "");

function useLoad<T>(fn: () => Promise<T>) {
  const [d, setD] = useState<T | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { fn().then(setD).catch((e) => setErr(String(e).replace(/^Error: /, ""))); }, []); // eslint-disable-line
  return { d, err };
}

function Facts({ items }: { items: [string, React.ReactNode][] }) {
  return <dl className="facts">{items.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

function Loading() {
  return <div aria-busy="true"><div className="tiles">{[0, 1, 2, 3].map((i) => <div key={i} className="skel" style={{ height: 88 }} />)}</div><div className="skel" style={{ height: 300 }} /></div>;
}

export function ArtistPage({ name }: { name: string }) {
  const { d, err } = useLoad(() => api.artist(name));
  if (err) return <div className="callout warn" role="alert">{err} <a href={href.home()}>Back to My Music</a></div>;
  if (!d) return <Loading />;
  const h = d.headline;
  const r = d.records;
  return (
    <div className="artist">
      <div className="crumbs"><a href={href.home()}>My Music</a> / Artist</div>
      <header className="pagehead"><h1>{d.artist}</h1>
        <span className="muted">#{h.rank} of {fmt(h.artists_total)} artists · {fmt(h.share, 1)}% of all your music time</span>
        <a className="chip" href={href.ask(`"${d.artist}" monthly hours`)}>Ask about {d.artist}</a>
      </header>
      <div className="tiles">
        {[["Hours", fmt(h.hours, 1)], ["Plays (30s+)", fmt(h.plays)], ["Songs played", fmt(h.tracks)], ["Days listened", fmt(h.active_days)]].map(([l, v]) =>
          <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}
      </div>
      <div className="card">
        <h2>Hours per month</h2>
        <Chart result={d.monthly} height={260} />
      </div>
      <div className="grid2">
        <div className="card">
          <h2>Songs</h2>
          <div className="table-wrap" tabIndex={0} aria-label={`${d.artist} songs`}>
            <table><thead><tr><th>#</th><th>Song</th><th className="n">Hours</th><th className="n">Plays</th><th>First played</th></tr></thead>
              <tbody>{d.tracks.map((t: any, i: number) => (
                <tr key={t.track}><td className="n muted">{i + 1}</td><td><a href={href.track(d.artist, t.track)}>{t.track}</a></td>
                  <td className="n">{fmt(t.hours)}</td><td className="n">{fmt(t.plays)}</td><td>{fmtDate(t.first_played)}</td></tr>))}</tbody></table>
          </div>
        </div>
        <div className="card">
          <h2>Year by year</h2>
          <table><thead><tr><th>Year</th><th className="n">Hours</th><th className="n">Plays</th><th className="n">Rank that year</th><th className="n">Share</th></tr></thead>
            <tbody>{d.years.map((y: any) => (
              <tr key={y.year}><td>{y.year}</td><td className="n">{fmt(y.hours)}</td><td className="n">{fmt(y.plays)}</td>
                <td className="n">#{y.rank}</td><td className="n">{fmt(y.share, 1)}%</td></tr>))}</tbody></table>
          <p className="note">Rank and share are among all artists that year, by hours.</p>
        </div>
      </div>
      <div className="grid2">
        <div className="card"><h2>When you play {d.artist}</h2><Chart result={d.clock} height={280} /></div>
        <div className="card">
          <h2>Records</h2>
          <Facts items={[
            ["First play", <>{dt(h.first_ts)}{h.first_track && <> · <a href={href.track(d.artist, h.first_track)}>{h.first_track}</a></>}</>],
            ["Latest play", <>{dt(h.last_ts)}{h.last_track && <> · <a href={href.track(d.artist, h.last_track)}>{h.last_track}</a></>}</>],
            ["Biggest month", r.peak_month ? `${new Date(r.peak_month.month).toLocaleDateString("en-GB", { month: "long", year: "numeric" })}: ${fmt(r.peak_month.hours)} h` : "–"],
            ["Biggest day", r.best_day ? `${fmtDate(r.best_day.day)}: ${fmt(r.best_day.hours)} h, ${fmt(r.best_day.plays)} plays` : "–"],
            ["Longest run of days", r.streak ? `${r.streak.days} days (${fmtDate(r.streak.start)} – ${fmtDate(r.streak.end)})` : "–"],
            ["Skip rate", `${fmt(h.skip_rate)}%`],
          ]} />
          <h2 style={{ marginTop: "1rem" }}>Albums</h2>
          <table><thead><tr><th>Album</th><th className="n">Hours</th><th className="n">Songs</th></tr></thead>
            <tbody>{d.albums.map((a: any) => <tr key={a.album}><td><a href={href.album(d.artist, a.album)}>{a.album}</a></td><td className="n">{fmt(a.hours)}</td><td className="n">{a.tracks}</td></tr>)}</tbody></table>
        </div>
      </div>
    </div>
  );
}

export function TrackPage({ artist, track }: { artist: string; track: string }) {
  const { d, err } = useLoad(() => api.track(artist, track));
  if (err) return <div className="callout warn" role="alert">{err} <a href={href.artist(artist)}>Go to {artist}</a></div>;
  if (!d) return <Loading />;
  const h = d.headline;
  const mins = (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.round((ms % 60000) / 1000)).padStart(2, "0")}`;
  return (
    <div className="track">
      <div className="crumbs"><a href={href.home()}>My Music</a> / <a href={href.artist(d.artist)}>{d.artist}</a> / Song</div>
      <header className="pagehead"><h1>{d.track}</h1>
        <span className="muted">by <a href={href.artist(d.artist)}>{d.artist}</a>{h.albums?.length ? ` · ${h.albums.join(", ")}` : ""}</span>
        <a className="chip" href={href.ask(`song "${d.track}" by ${d.artist} plays per month`)}>Ask about this song</a>
      </header>
      <div className="tiles">
        {[["Plays (30s+)", fmt(h.plays)], ["Hours", fmt(h.hours, 1)], ["Played to the end", fmt(h.played_to_end)], ["Days played", fmt(h.active_days)]].map(([l, v]) =>
          <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}
      </div>
      <div className="card"><h2>Plays per month</h2><Chart result={d.monthly} height={260} /></div>
      <div className="grid2">
        <div className="card">
          <h2>Facts</h2>
          <Facts items={[
            ["Rank among all your songs", `#${fmt(h.rank)} by plays`],
            [`Rank among ${d.artist} songs`, `#${fmt(h.rank_in_artist)}`],
            ["First play", dt(h.first_ts)], ["Latest play", dt(h.last_ts)],
            ["Song length (longest stream)", mins(h.longest_ms)],
            ["Skip rate", `${fmt(h.skip_rate)}%`],
            ["All streams, any length", fmt(h.streams)],
            ["Longest run of days", d.records.streak ? `${d.records.streak.days} days from ${fmtDate(d.records.streak.start)}` : "–"],
          ]} />
          <h2 style={{ marginTop: "1rem" }}>Most plays in one day</h2>
          <table><tbody>{d.top_days.map((x: any) => <tr key={x.day}><td>{fmtDate(x.day)}</td><td className="n">{x.plays} plays</td></tr>)}</tbody></table>
        </div>
        <div className="card">
          <h2>Year by year</h2>
          <table><thead><tr><th>Year</th><th className="n">Plays</th><th className="n">Hours</th></tr></thead>
            <tbody>{d.years.map((y: any) => <tr key={y.year}><td>{y.year}</td><td className="n">{fmt(y.plays)}</td><td className="n">{fmt(y.hours)}</td></tr>)}</tbody></table>
          <h2 style={{ marginTop: "1rem" }}>When you play it</h2>
          <Chart result={d.clock} height={260} />
        </div>
      </div>
    </div>
  );
}

export function AlbumPage({ artist, album }: { artist: string; album: string }) {
  const { d, err } = useLoad(() => api.album(artist, album));
  if (err) return <div className="callout warn" role="alert">{err} <a href={href.artist(artist)}>Go to {artist}</a></div>;
  if (!d) return <Loading />;
  const h = d.headline;
  return (
    <div className="album">
      <div className="crumbs"><a href={href.home()}>My Music</a> / <a href={href.artist(d.artist)}>{d.artist}</a> / Album</div>
      <header className="pagehead"><h1>{d.album}</h1>
        <span className="muted">by <a href={href.artist(d.artist)}>{d.artist}</a> · #{fmt(h.rank)} of your albums by hours</span></header>
      <div className="tiles">
        {[["Hours", fmt(h.hours, 1)], ["Plays (30s+)", fmt(h.plays)], ["Songs played", fmt(h.tracks)], ["Days listened", fmt(h.active_days)]].map(([l, v]) =>
          <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}
      </div>
      <div className="card"><h2>Hours per month</h2><Chart result={d.monthly} height={240} /></div>
      <div className="grid2">
        <div className="card"><h2>Songs on this album</h2>
          <table><thead><tr><th>#</th><th>Song</th><th className="n">Plays</th><th className="n">Hours</th><th className="n">Skip rate</th></tr></thead>
            <tbody>{d.tracks.map((t: any, i: number) => <tr key={t.track}><td className="n muted">{i + 1}</td><td><a href={href.track(d.artist, t.track)}>{t.track}</a></td>
              <td className="n">{fmt(t.plays)}</td><td className="n">{fmt(t.hours)}</td><td className="n">{fmt(t.skip_rate)}%</td></tr>)}</tbody></table></div>
        <div className="card"><h2>Year by year</h2>
          <table><thead><tr><th>Year</th><th className="n">Hours</th><th className="n">Plays</th></tr></thead>
            <tbody>{d.years.map((y: any) => <tr key={y.year}><td>{y.year}</td><td className="n">{fmt(y.hours)}</td><td className="n">{fmt(y.plays)}</td></tr>)}</tbody></table>
          <dl className="facts" style={{ marginTop: "1rem" }}>
            <div><dt>First play</dt><dd>{dt(h.first_ts)}</dd></div><div><dt>Latest play</dt><dd>{dt(h.last_ts)}</dd></div>
            <div><dt>Longest run of days</dt><dd>{d.records.streak ? `${d.records.streak.days} days from ${fmtDate(d.records.streak.start)}` : "–"}</dd></div>
            <div><dt>Skip rate</dt><dd>{fmt(h.skip_rate)}%</dd></div>
          </dl></div>
      </div>
    </div>
  );
}
