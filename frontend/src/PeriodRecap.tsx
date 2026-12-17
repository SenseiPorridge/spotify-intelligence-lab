import { useEffect, useState } from "react";
import { api, fmt, fmtDate } from "./api";
import { href } from "./nav";
import { ShareButton } from "./ShareButton";

export function RecapTabs({ on }: { on: "year" | "month" | "week" }) {
  return (
    <nav className="tabs" aria-label="Recap period">
      {(["year", "month", "week"] as const).map((k) => (
        <a key={k} href={k === "year" ? href.recap() : href.periodRecap(k)} className={on === k ? "on" : ""}
           aria-current={on === k ? "page" : undefined}>{k[0].toUpperCase() + k.slice(1)}</a>
      ))}
    </nav>
  );
}

export function PeriodRecapPage({ kind, keyId }: { kind: "month" | "week"; keyId: string | null }) {
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setErr(null); setD(null);
    api.periodRecap(kind, keyId).then(setD).catch((e) => setErr(String(e).replace(/^Error: /, "")));
  }, [kind, keyId]);
  if (err) return <div className="callout warn" role="alert">{err} <a href={href.periodRecap(kind)}>Latest {kind}</a></div>;
  if (!d) return <div aria-busy="true"><div className="skel" style={{ height: 300 }} /></div>;
  const h = d.headline, prev = d.previous;
  const delta = prev && prev.hours > 0 ? (100 * (h.hours - prev.hours)) / prev.hours : null;
  const maxH = Math.max(...d.days.map((x: any) => x.hours), 1e-9);
  const List = ({ rows, link }: { rows: any[]; link: (r: any) => string }) => (
    <ol className="podium">{rows.map((r) => <li key={r.name}><a href={link(r)}>{r.name}</a><span>{fmt(r.plays)} plays · {fmt(r.hours)} h</span></li>)}</ol>
  );
  const card = {
    kicker: `${kind === "month" ? "Month" : "Week"} recap`, title: d.label,
    stats: [["Hours", fmt(h.hours)], ["Plays", fmt(h.plays)], ["Artists", fmt(h.artists)], ["Active days", `${h.active_days}/${h.days_in_period}`]] as [string, string][],
    lists: [
      { heading: "Top artists", rows: d.top_artists.map((r: any) => [r.name, `${fmt(r.plays)} plays`]) },
      { heading: "Top songs", rows: d.top_tracks.map((r: any) => [r.name, `${fmt(r.plays)} plays`]) },
      { heading: "Top albums", rows: d.top_albums.map((r: any) => [r.name, `${fmt(r.plays)} plays`]) },
    ],
    bars: d.days.map((x: any) => ({ label: x.day, value: x.hours })),
    barsCaption: `Hours per day, ${fmtDate(d.range.from)} to ${fmtDate(d.range.to)}`,
  };
  return (
    <div className="recap">
      <header className="pagehead"><h1>{d.label}</h1><RecapTabs on={kind} />
        <span className="stepper">
          {d.prev_key ? <a href={href.periodRecap(kind, d.prev_key)} aria-label={`Previous ${kind}`}>← Previous</a> : <span className="note">← Previous</span>}
          {d.next_key ? <a href={href.periodRecap(kind, d.next_key)} aria-label={`Next ${kind}`}>Next →</a> : <span className="note">Next →</span>}
        </span>
        <ShareButton card={card} filename={`recap-${d.key}.png`} />
      </header>
      {!h.covers_full_period && <div className="callout warn">Your history does not cover all of this {kind}, so these totals are for the part it does cover.</div>}
      <div className="tiles">{[["Hours listened", fmt(h.hours)], ["Plays (30s+)", fmt(h.plays)], ["Different artists", fmt(h.artists)], ["Days with music", `${h.active_days} of ${h.days_in_period}`]]
        .map(([l, v]) => <div key={l} className="tile"><div className="v">{v}</div><div className="l">{l}</div></div>)}</div>
      <p className="lede">
        {fmt(h.minutes, 0)} minutes of music
        {delta != null ? `, ${delta >= 0 ? "up" : "down"} ${fmt(Math.abs(delta), 0)}% on ${prev.label}` : ""}.
        {d.top_artists[0] && d.top_artist_share != null && <> <a href={href.artist(d.top_artists[0].name)}>{d.top_artists[0].name}</a> was {fmt(d.top_artist_share, 1)}% of it.</>}
      </p>
      <div className="card"><h2>Hours per day</h2>
        <div className="daybars" role="img" aria-label={`Hours per day: busiest ${d.busiest_day ? fmtDate(d.busiest_day.day) + ", " + fmt(d.busiest_day.hours) + " hours" : "none"}`}>
          {d.days.map((x: any) => <div key={x.day} className={x.hours ? "" : "zero"} title={`${fmtDate(x.day)}: ${fmt(x.hours)} h, ${x.plays} plays`} style={{ height: `${Math.max(2, (100 * x.hours) / maxH)}%` }} />)}
        </div>
        <p className="note">{kind === "week" ? "Monday to Sunday." : "One bar per day of the month."} Hover a bar for the day's figures.</p>
      </div>
      <div className="grid2">
        <div className="card"><h2>Top artists</h2><List rows={d.top_artists} link={(r) => href.artist(r.name)} /></div>
        <div className="card"><h2>Top songs</h2><List rows={d.top_tracks} link={(r) => href.track(r.artist, r.track)} /></div>
      </div>
      <div className="grid2">
        <div className="card"><h2>Top albums</h2><List rows={d.top_albums} link={(r) => href.album(r.artist, r.name.split(" — ")[0])} /></div>
        <div className="card"><h2>Highlights</h2>
          <dl className="facts">
            {[
              d.busiest_day && ["Busiest day", `${fmtDate(d.busiest_day.day)}: ${fmt(d.busiest_day.hours)} h, ${fmt(d.busiest_day.plays)} plays`],
              d.longest_streak && ["Longest streak", `${d.longest_streak.days} day${d.longest_streak.days === 1 ? "" : "s"} from ${fmtDate(d.longest_streak.start)}`],
              d.favourite_hour && ["Favourite hour", `${String(d.favourite_hour.h).padStart(2, "0")}:00 (${fmt(d.favourite_hour.hours)} h)`],
              d.most_replayed_day && ["Most replays in a day", `“${d.most_replayed_day.track}”, ${d.most_replayed_day.n} plays on ${fmtDate(d.most_replayed_day.day)}`],
              d.new_artists.count != null && ["Artists new to you", fmt(d.new_artists.count)],
              ["Skip rate", `${fmt(h.skip_rate)}%`],
              prev && ["Previous " + kind, `${fmt(prev.hours)} h, ${fmt(prev.plays)} plays (${prev.label})`],
            ].filter(Boolean).map((x: any) => <div key={x[0]}><dt>{x[0]}</dt><dd>{x[1]}</dd></div>)}
          </dl>
        </div>
      </div>
      {d.new_artists.top.length > 0 && (
        <div className="card"><h2>New to you this {kind}</h2>
          <ol className="podium">{d.new_artists.top.map((r: any) => <li key={r.artist}><a href={href.artist(r.artist)}>{r.artist}</a><span>{fmt(r.plays)} plays · {fmt(r.hours)} h</span></li>)}</ol>
          <p className="note">{d.definitions.new}</p></div>
      )}
      <p className="note">{d.definitions.top} {d.definitions.comparison} {kind === "week" && d.definitions.week}</p>
    </div>
  );
}
