import { useEffect, useState } from "react";
import { api, type Answer, type Saved, type Spec } from "./api";
import { ResultView } from "./Ask";
import { href } from "./nav";

/** "Save" on an answer: asks for a name, then stores the question so it re-runs on today's data. */
export function SaveButton({ spec, question }: { spec: Spec; question: string | null }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(question ?? "");
  const [pinned, setPinned] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setDone(null); setOpen(false); setTitle(question ?? ""); }, [spec, question]);
  if (done) return <span className="note" role="status">Saved as “{done}”. <a href={href.saved()}>See saved questions</a></span>;
  if (!open) return <button className="ghost" onClick={() => setOpen(true)}>Save question</button>;
  return (
    <form className="saverow" onSubmit={async (e) => {
      e.preventDefault();
      try { await api.save(title, question, spec, pinned); setDone(title || "Untitled question"); }
      catch (x) { setErr(String(x)); }
    }}>
      <input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} aria-label="Name for this saved question" placeholder="Name it" />
      <label className="tog"><input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} /> Pin to My Music</label>
      <button>Save</button>
      <button type="button" className="ghost" onClick={() => setOpen(false)}>Cancel</button>
      {err && <span className="note">{err}</span>}
    </form>
  );
}

export function SavedPage() {
  const [items, setItems] = useState<Saved[] | null>(null);
  const [open, setOpen] = useState<Record<number, Answer | "loading">>({});
  const [err, setErr] = useState<string | null>(null);
  const load = () => api.saved().then(setItems).catch((e) => setErr(String(e)));
  useEffect(() => { load(); }, []);

  const toggle = async (s: Saved) => {
    if (open[s.id]) { const { [s.id]: _, ...rest } = open; setOpen(rest); return; }
    setOpen({ ...open, [s.id]: "loading" });
    try { const a = await api.query(s.spec); setOpen((o) => ({ ...o, [s.id]: a })); }
    catch (e) { setErr(String(e)); }
  };
  const rename = async (s: Saved) => {
    const t = prompt("New name", s.title);
    if (t != null) { await api.updateSaved(s.id, { title: t }); load(); }
  };

  return (
    <div className="saved">
      <header className="pagehead"><h1>Saved questions</h1>
        <span className="muted">Saved questions re-run on your latest data each time you open them.</span></header>
      {err && <div className="callout bad" role="alert">{err}</div>}
      {items && items.length === 0 && (
        <div className="card empty"><b>Nothing saved yet</b>Ask a question, then press “Save question” under the answer.
          <div><a href={href.ask()}>Go to Ask</a></div></div>
      )}
      {items && items.length > 0 && (
        <ul className="saved-list card">
          {items.map((s) => {
            const a = open[s.id];
            return (
              <li key={s.id}>
                <div className="saved-item">
                  <span className="t">{s.pinned && <span className="pin" aria-label="Pinned">★ </span>}{s.title}</span>
                  {s.question && s.question !== s.title && <span className="muted">“{s.question}”</span>}
                  <button className="ghost" aria-expanded={!!a} onClick={() => toggle(s)}>{a ? "Hide" : "Show answer"}</button>
                  {s.question && <a href={href.ask(s.question)}>Open in Ask</a>}
                  <button className="ghost" onClick={async () => { await api.updateSaved(s.id, { pinned: !s.pinned }); load(); }}>{s.pinned ? "Unpin" : "Pin to My Music"}</button>
                  <button className="ghost" onClick={() => rename(s)}>Rename</button>
                  <button className="ghost" onClick={async () => { if (confirm(`Delete “${s.title}”?`)) { await api.deleteSaved(s.id); load(); } }}>Delete</button>
                </div>
                {a === "loading" && <div className="skel" style={{ height: 200 }} />}
                {a && a !== "loading" && (a.result ? <ResultView r={a.result} compact /> : <div className="callout warn">{a.error}</div>)}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** Pinned saved questions, drawn live on the home page. */
export function PinnedAnswers() {
  const [items, setItems] = useState<{ s: Saved; a: Answer | null }[]>([]);
  useEffect(() => {
    api.saved().then(async (all) => {
      const pinned = all.filter((s) => s.pinned);
      setItems(pinned.map((s) => ({ s, a: null })));
      for (const s of pinned) {
        const a = await api.query(s.spec).catch(() => null);
        setItems((cur) => cur.map((x) => (x.s.id === s.id ? { s, a } : x)));
      }
    }).catch(() => {});
  }, []);
  if (!items.length) return null;
  return (
    <>
      {items.map(({ s, a }) => (
        <div key={s.id} className="card">
          <h2>★ {s.title}</h2>
          {a?.result ? <ResultView r={a.result} compact /> : <div className="skel" style={{ height: 240 }} />}
        </div>
      ))}
    </>
  );
}
