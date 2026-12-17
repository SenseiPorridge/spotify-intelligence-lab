import { useEffect, useState } from "react";
import { api, fmt, fmtDate, type Result, type Spec } from "./api";
import { Chart } from "./Chart";
import { href } from "./nav";

// The insights feed: automatic findings, each with its exact numbers, how it was worked out, a sparkline,
// and links to the page and chart behind it. Every number comes from the backend's rules (sil/feed.py).

export interface Finding {
  id: string;
  kind: string;
  title: string;
  text: string;
  date: string;
  score: number;
  facts: { label: string; value: string | number }[];
  links: ({ to: string; label: string } & Record<string, any>)[];
  chart_spec: Partial<Spec> | null;
  ask: string | null;
  spark: { unit: string; points: { label: string; value: number; hi: boolean }[] } | null;
  how: string;
}

export const KIND_LABEL: Record<string, string> = {
  surge: "Surge", new_obsession: "New obsession", comeback: "Comeback", went_quiet: "Gone quiet",
  streak: "Streak", artist_streak: "Artist streak", on_repeat: "On repeat", record: "Record",
  season_change: "Season", genre_shift: "Genres", milestone: "Milestone",
};

export function linkHref(l: Finding["links"][number]): string {
  switch (l.to) {
    case "artist": return href.artist(l.name);
    case "track": return href.track(l.artist, l.track);
    case "periodrecap": return href.periodRecap(l.kind, l.key);
    case "recap": return href.recap(l.year);
    case "habits": return href.habits();
    case "history": return href.history();
    case "ask": return href.ask(l.q);
    default: return href.home();
  }
}

function Spark({ s }: { s: NonNullable<Finding["spark"]> }) {
  const max = Math.max(1, ...s.points.map((p) => p.value));
  const w = 100 / s.points.length;
  const desc = s.points.map((p) => `${p.label}: ${fmt(p.value, s.unit === "plays" ? 0 : 1)}`).join(", ");
  return (
    <figure className="spark" aria-label={`${s.unit} per month. ${desc}`}>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-hidden="true">
        {s.points.map((p, i) => {
          const h = (p.value / max) * 38;
          return <rect key={p.label} x={i * w + w * 0.12} width={w * 0.76} y={40 - Math.max(h, p.value ? 0.8 : 0)}
            height={Math.max(h, p.value ? 0.8 : 0)} rx={0.6} className={p.hi ? "hi" : ""}><title>{p.label}: {fmt(p.value, s.unit === "plays" ? 0 : 1)} {s.unit}</title></rect>;
        })}
      </svg>
      <figcaption className="muted"><span>{s.points[0].label}</span><span>{s.unit} per month</span><span>{s.points[s.points.length - 1].label}</span></figcaption>
    </figure>
  );
}

const showValue = (v: string | number) =>
  typeof v === "number" ? fmt(v, Number.isInteger(v) ? 0 : 2) : /^\d{4}-\d{2}-\d{2}$/.test(v) ? fmtDate(v) : v;

export function InsightCard({ f, compact = false }: { f: Finding; compact?: boolean }) {
  const [chart, setChart] = useState<Result | null | "loading" | "error">(null);
  const toggle = () => {
    if (chart) { setChart(null); return; }
    setChart("loading");
    api.query(f.chart_spec as Spec).then((a) => setChart(a.result ?? "error")).catch(() => setChart("error"));
  };
  return (
    <article className={`finding k-${f.kind}`}>
      <div className="fhead"><span className="tag">{KIND_LABEL[f.kind] ?? f.kind}</span><span className="muted">{fmtDate(f.date)}</span></div>
      <h3>{f.title}</h3>
      <p>{f.text}</p>
      {!compact && f.spark && <Spark s={f.spark} />}
      {!compact && (
        <dl className="facts">{f.facts.map((x) => <div key={x.label}><dt>{x.label}</dt><dd>{showValue(x.value)}</dd></div>)}</dl>
      )}
      <div className="flinks">
        {f.links.map((l) => <a key={l.label} href={linkHref(l)}>{l.label}</a>)}
        {!compact && f.chart_spec && <button className="link" onClick={toggle} aria-expanded={!!chart}>{chart ? "Hide chart" : "Show chart"}</button>}
        {f.ask && <a href={href.ask(f.ask)}>Open in Ask</a>}
      </div>
      {chart === "loading" && <div className="skel" style={{ height: 220 }} />}
      {chart === "error" && <div className="callout warn">That chart could not be drawn.</div>}
      {chart && typeof chart === "object" && <Chart result={chart} height={240} />}
      {!compact && <details className="how"><summary>How this was worked out</summary>{f.how}</details>}
    </article>
  );
}

export function InsightsPage() {
  const [asOf, setAsOf] = useState<string | null>(null);
  const [kind, setKind] = useState<string | null>(null);
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setD(null); setErr(null);
    api.insights(asOf).then(setD).catch((e) => setErr(String(e).replace(/^Error: /, "")));
  }, [asOf]);
  if (err) return <div className="callout warn" role="alert">{err}</div>;
  if (!d) return <div aria-busy="true"><div className="skel" style={{ height: 300 }} /></div>;
  if (d.empty) return <div className="callout warn">Import your listening history in the <a href={href.library()}>Data Library</a> to see insights.</div>;
  const items: Finding[] = d.items;
  const kinds = [...new Set(items.map((x) => x.kind))];
  const shown = kind ? items.filter((x) => x.kind === kind) : items;
  return (
    <div>
      <header className="pagehead"><h1>Insights</h1>
        <span className="muted">Findings worked out from your history up to {fmtDate(d.as_of)}, most interesting first</span>
        <label className="rangebar">As of
          <select value={asOf ?? ""} onChange={(e) => { setKind(null); setAsOf(e.target.value || null); }}>
            <option value="">Latest</option>
            {yearOptions(d.first_day, d.last_day).map((y) => <option key={y} value={`${y + 1}-01-01`}>End of {y}</option>)}
          </select></label>
      </header>
      <div className="examples" role="group" aria-label="Show only">
        <button className={`chip ${kind == null ? "on" : ""}`} onClick={() => setKind(null)} aria-pressed={kind == null}>All {items.length}</button>
        {kinds.map((k) => <button key={k} className={`chip ${kind === k ? "on" : ""}`} aria-pressed={kind === k}
          onClick={() => setKind(kind === k ? null : k)}>{KIND_LABEL[k] ?? k} {items.filter((x) => x.kind === k).length}</button>)}
      </div>
      {items.length === 0 && <div className="callout warn">Nothing stands out yet. Insights need a few months of history.</div>}
      <div className="findings">{shown.map((f) => <InsightCard key={f.id} f={f} />)}</div>
      <p className="muted small">Every number above is an exact count or sum from your export. Plays are streams of 30 seconds or more; hours count every stream.</p>
    </div>
  );
}

// "End of <year>" choices: every complete year after the first (a feed needs history before it).
function yearOptions(firstDay: string, lastDay: string): number[] {
  const first = +firstDay.slice(0, 4);
  const out: number[] = [];
  for (let y = +lastDay.slice(0, 4) - 1; y > first; y--) out.push(y);
  return out;
}
