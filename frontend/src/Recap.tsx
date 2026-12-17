import { useEffect, useState } from "react";
import { api, fmt, fmtDate } from "./api";
import { SERIES } from "./Chart";
import { href } from "./nav";
import { ShareButton } from "./ShareButton";
import { RecapTabs } from "./PeriodRecap";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export function RecapPage({ year: want }: { year: number | null }) {
  const [year, setYear] = useState<number | null>(want);
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setYear(want); }, [want]);
  useEffect(() => {
    setErr(null);
    const load = (y: number) => api.recap(y).then(setD).catch((e) => { setD(null); setErr(String(e).replace(/^Error: /, "")); });
    if (year) load(year);
    else api.status().then((s) => { const y = +s.last_day.slice(0, 4); setYear(y); }).catch((e) => setErr(String(e)));
  }, [year]);
  if (err) return <div className="callout warn" role="alert">{err} <a href={href.home()}>Back to My Music</a></div>;
  if (!d) return <div aria-busy="true"><div className="skel" style={{ height: 300 }} /></div>;
  const h = d.headline;
  const delta = h.prev_year_hours ? 100 * (h.hours - h.prev_year_hours) / h.prev_year_hours : null;
  const tiles: [string, string][] = [
    ["Minutes listened", fmt(h.minutes, 0)], ["Plays (30s+)", fmt(h.plays)],
    ["Different artists", fmt(h.artists)], ["Days with music", fmt(h.active_days)],
  ];
  const sprintArtists: string[] = d.sprint.artists;
  const rankAt = (a: string, m: number) => d.sprint.rows.find((r: any) => r.artist === a && r.m === m)?.rnk;
  const months = d.months.map((x: any) => x.m);
  const List = ({ rows, link }: { rows: any[]; link: (r: any) => string }) => (
    <ol className="podium">{rows.map((r) => <li key={r.name}><a href={link(r)}>{r.name}</a><span>{fmt(r.plays)} plays · {fmt(r.hours)} h</span></li>)}</ol>
  );
  return (
    <div className="recap">
      <header className="pagehead"><h1>{d.year} recap</h1><RecapTabs on="year" />
        <ShareButton filename={`recap-${d.year}.png`} card={{
          kicker: "Year recap", title: String(d.year),
          stats: [["Hours", fmt(h.hours, 0)], ["Plays", fmt(h.plays)], ["Artists", fmt(h.artists)], ["Active days", fmt(h.active_days)]],
          lists: [
            { heading: "Top artists", rows: d.top_artists.map((r: any) => [r.name, `${fmt(r.plays)} plays`]) },
            { heading: "Top songs", rows: d.top_tracks.map((r: any) => [r.name, `${fmt(r.plays)} plays`]) },
            { heading: "Top albums", rows: d.top_albums.map((r: any) => [r.name, `${fmt(r.plays)} plays`]) },
          ],
          bars: d.months.map((m: any) => ({ label: MONTHS[m.m - 1], value: m.hours })),
          barsCaption: "Hours per month, January to December",
        }} />
        <label className="rangebar">Year
          <select value={d.year} onChange={(e) => setYear(+e.target.value)}>{d.years_available.map((y: number) => <option key={y}>{y}</option>)}</select></label>
      </header>
      {!h.covers_full_year && <div className="callout warn">Your history does not cover all of {d.year}, so these totals are for the part it does cover.</div>}
      <div className="tiles">{tiles.map(([l, v]) => <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}</div>
      <p className="lede">
        {fmt(h.hours, 0)} hours of music{delta != null ? `, ${delta >= 0 ? "up" : "down"} ${fmt(Math.abs(delta), 0)}% on ${d.year - 1}` : ""}.
        {d.top_artist_share != null && <> Your top artist, <a href={href.artist(sprintArtists[0])}>{sprintArtists[0]}</a>, was {fmt(d.top_artist_share, 1)}% of it.</>}
        {d.podcast_hours ? ` Plus ${fmt(d.podcast_hours, 0)} hours of podcasts.` : ""}
      </p>
      <div className="grid2">
        <div className="card"><h2>Top artists</h2><List rows={d.top_artists} link={(r) => href.artist(r.name)} /></div>
        <div className="card"><h2>Top songs</h2><List rows={d.top_tracks} link={(r) => href.track(r.artist, r.track)} /></div>
      </div>
      <div className="grid2">
        <div className="card"><h2>Top albums</h2><List rows={d.top_albums} link={(r) => href.album(r.artist, r.name.split(" — ")[0])} /></div>
        <div className="card">
          <h2>Highlights</h2>
          <dl className="facts">
            {[
              d.busiest_day && ["Busiest day", `${fmtDate(d.busiest_day.day)}: ${fmt(d.busiest_day.hours)} h, ${fmt(d.busiest_day.plays)} plays`],
              d.biggest_month && ["Biggest month", `${new Date(d.biggest_month.month).toLocaleDateString("en-GB", { month: "long" })}: ${fmt(d.biggest_month.hours)} h`],
              d.longest_streak && ["Longest streak", `${d.longest_streak.days} days from ${fmtDate(d.longest_streak.start)}`],
              d.favourite_weekday && ["Favourite day", `${DAYS[d.favourite_weekday.d - 1]} (${fmt(d.favourite_weekday.hours, 0)} h)`],
              d.favourite_hour && ["Favourite hour", `${String(d.favourite_hour.h).padStart(2, "0")}:00 (${fmt(d.favourite_hour.hours, 0)} h)`],
              d.most_replayed_day && ["Most replays in a day", `“${d.most_replayed_day.track}”, ${d.most_replayed_day.n} plays on ${fmtDate(d.most_replayed_day.day)}`],
              d.new_artists.count != null && ["Artists new to you", fmt(d.new_artists.count)],
              ["Skip rate", `${fmt(h.skip_rate)}%`], ["On shuffle", `${fmt(h.shuffle_pct)}%`],
            ].filter(Boolean).map((x: any) => <div key={x[0]}><dt>{x[0]}</dt><dd>{x[1]}</dd></div>)}
          </dl>
        </div>
      </div>
      <div className="grid2">
        <div className="card">
          <h2>Artist race: your top five, month by month</h2>
          <div className="table-wrap"><table className="race"><thead><tr><th>Artist</th>{months.map((m: number) => <th key={m} className="n">{MONTHS[m - 1]}</th>)}</tr></thead>
            <tbody>{sprintArtists.map((a, i) => <tr key={a}><td><span className="dot" style={{ background: SERIES[i] }} /><a href={href.artist(a)}>{a}</a></td>
              {months.map((m: number) => { const r = rankAt(a, m); return <td key={m} className={`n ${r === 1 ? "first" : ""}`}>{r ? `#${r}` : "–"}</td>; })}</tr>)}</tbody></table></div>
          <p className="note">{d.definitions.sprint}</p>
        </div>
        <div className="card">
          <h2>Top artist of each month</h2>
          <table><thead><tr><th>Month</th><th>Artist</th><th className="n">Hours</th><th className="n">Of month</th></tr></thead>
            <tbody>{d.months.map((x: any) => <tr key={x.m}><td>{MONTHS[x.m - 1]}</td><td><a href={href.artist(x.top_artist)}>{x.top_artist}</a></td>
              <td className="n">{fmt(x.top_artist_hours)}</td><td className="n">{fmt(100 * x.top_artist_hours / x.hours, 0)}%</td></tr>)}</tbody></table>
        </div>
      </div>
      {d.new_artists.top.length > 0 && (
        <div className="card"><h2>Your new favourites of {d.year}</h2>
          <ol className="podium">{d.new_artists.top.map((r: any) => <li key={r.artist}><a href={href.artist(r.artist)}>{r.artist}</a>
            <span>first played {fmtDate(String(r.first_ts).slice(0, 10))} · {fmt(r.hours)} h</span></li>)}</ol>
          <p className="note">{d.definitions.new}</p></div>
      )}
      <GenreCard year={d.year} />
      <p className="note">{d.definitions.top} {d.definitions.comparison}</p>
    </div>
  );
}

function GenreCard({ year }: { year: number }) {
  const [g, setG] = useState<any>(null);
  useEffect(() => { api.genres(`${year}-01-01`, `${year + 1}-01-01`).then(setG).catch(() => setG(null)); }, [year]);
  if (!g) return null;
  if (!g.coverage.looked_up_any) return (
    <div className="card"><h2>Genres and release years</h2>
      <p className="note">Not looked up yet. Turn it on in <a href="#/library">Data Library</a> (free, from MusicBrainz).</p></div>
  );
  const maxG = Math.max(...g.genres.map((x: any) => x.hours), 1);
  const maxD = Math.max(...g.decades.map((x: any) => x.pct), 1);
  return (
    <div className="grid2">
      <div className="card"><h2>Top genres</h2>
        <table><tbody>{g.genres.map((x: any) => <tr key={x.genre}><td>{x.genre}</td>
          <td style={{ width: "45%" }}><div style={{ height: 8, borderRadius: 4, background: SERIES[0], width: `${100 * x.hours / maxG}%` }} /></td>
          <td className="n">{fmt(x.pct, 0)}%</td></tr>)}</tbody></table>
        <p className="note">{g.definitions.genres} Known for {fmt(g.coverage.genre_pct, 0)}% of this year's listening.</p></div>
      <div className="card"><h2>When your music is from</h2>
        {g.median_release_year && <p className="lede">Half your plays were of music released in {g.median_release_year} or earlier.</p>}
        <table><tbody>{g.decades.map((x: any) => <tr key={x.decade}><td>{x.decade}s</td>
          <td style={{ width: "55%" }}><div style={{ height: 8, borderRadius: 4, background: SERIES[1], width: `${100 * x.pct / maxD}%` }} /></td>
          <td className="n">{fmt(x.pct, 0)}%</td></tr>)}</tbody></table>
        <p className="note">{g.definitions.decades} Known for {fmt(g.coverage.year_pct, 0)}% of this year's listening.</p></div>
    </div>
  );
}
