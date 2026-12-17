import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { AskPage } from "./Ask";
import { Home } from "./Home";
import { Library } from "./Library";
import "./styles.css";

type Page = "home" | "ask" | "library";

function App() {
  // ?q=... opens the Ask page with that question (handy for bookmarks).
  const initialQ = new URLSearchParams(location.search).get("q");
  const [page, setPage] = useState<Page>(initialQ ? "ask" : "home");
  const [seed, setSeed] = useState<string | null>(initialQ);
  const [version, setVersion] = useState(0);
  const ask = (q: string) => { setSeed(q); setPage("ask"); };
  useEffect(() => { document.title = `${page === "home" ? "My Music" : page === "ask" ? "Ask" : "Data Library"} · Spotify Intelligence Lab`; }, [page]);
  const nav: [Page, string][] = [["home", "My Music"], ["ask", "Ask"], ["library", "Data Library"]];
  return (
    <div className="app">
      <a className="skip" href="#content">Skip to content</a>
      <nav className="side" aria-label="Main">
        <div className="brand">Spotify<br />Intelligence Lab</div>
        {nav.map(([p, l]) => <button key={p} className={page === p ? "on" : ""} aria-current={page === p ? "page" : undefined} onClick={() => setPage(p)}>{l}</button>)}
      </nav>
      <main id="content" tabIndex={-1}>
        {page === "home" && <Home key={version} onAsk={ask} onImport={() => setPage("library")} />}
        {page === "ask" && <AskPage seed={seed} onSeedUsed={() => setSeed(null)} />}
        {page === "library" && <Library onChanged={() => setVersion((v) => v + 1)} />}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
