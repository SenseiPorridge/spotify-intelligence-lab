import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { AskPage } from "./Ask";
import { Home } from "./Home";
import { Library } from "./Library";
import { AlbumPage, ArtistPage, TrackPage } from "./Pages";
import { HabitsPage, HistoryPage, TopPage } from "./Explore";
import { RecapPage } from "./Recap";
import { PeriodRecapPage } from "./PeriodRecap";
import { SavedPage } from "./Saved";
import { InsightsPage } from "./Insights";
import { go, href, parseRoute, type Route } from "./nav";
import "./styles.css";

const TITLES: Record<Route["page"], string> = {
  home: "My Music", ask: "Ask", saved: "Saved", library: "Data Library", artist: "Artist", track: "Track", album: "Album", top: "Top charts", recap: "Recap", periodrecap: "Recap", habits: "Habits", history: "History", insights: "Insights",
};

function App() {
  // Old-style ?q=… links still open the Ask page.
  const legacyQ = new URLSearchParams(location.search).get("q");
  if (legacyQ && !location.hash) history.replaceState(null, "", location.pathname + href.ask(legacyQ));

  const [route, setRoute] = useState<Route>(parseRoute(location.hash));
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const on = () => { setRoute(parseRoute(location.hash)); document.getElementById("content")?.focus(); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    const what = route.page === "artist" ? route.name : route.page === "album" ? route.album : route.page === "track" ? route.track : TITLES[route.page];
    document.title = `${what} · Spotify Intelligence Lab`;
  }, [route]);

  const ask = (q: string) => go(href.ask(q));
  const nav: [Route["page"], string, string][] = [
    ["home", "My Music", href.home()], ["insights", "Insights", href.insights()], ["top", "Top charts", href.top()], ["recap", "Recap", href.recap()],
    ["habits", "Habits", href.habits()], ["history", "History", href.history()], ["ask", "Ask", href.ask()], ["saved", "Saved", href.saved()],
    ["library", "Data Library", href.library()],
  ];
  return (
    <div className="app">
      <a className="skip" href="#content" onClick={(e) => { e.preventDefault(); document.getElementById("content")?.focus(); }}>Skip to content</a>
      <nav className="side" aria-label="Main">
        <div className="brand">Spotify<br />Intelligence Lab</div>
        {nav.map(([p, l, h]) => (
          <a key={p} href={h} className={`navlink ${(route.page === p || (p === "recap" && route.page === "periodrecap")) ? "on" : ""}`} aria-current={route.page === p || (p === "recap" && route.page === "periodrecap") ? "page" : undefined}>{l}</a>
        ))}
      </nav>
      <main id="content" tabIndex={-1}>
        {route.page === "home" && <Home key={version} onAsk={ask} onImport={() => go(href.library())} />}
        {route.page === "ask" && <AskPage seed={route.q} onSeedUsed={() => {}} />}
        {route.page === "saved" && <SavedPage key={version} />}
        {route.page === "library" && <Library onChanged={() => setVersion((v) => v + 1)} />}
        {route.page === "artist" && <ArtistPage key={route.name} name={route.name} />}
        {route.page === "album" && <AlbumPage key={route.artist + "/" + route.album} artist={route.artist} album={route.album} />}
        {route.page === "top" && <TopPage key={route.kind} kind={route.kind} />}
        {route.page === "periodrecap" && <PeriodRecapPage key={route.kind} kind={route.kind} keyId={route.key} />}
        {route.page === "recap" && <RecapPage year={route.year} />}
        {route.page === "habits" && <HabitsPage />}
        {route.page === "history" && <HistoryPage />}
        {route.page === "insights" && <InsightsPage />}
        {route.page === "track" && <TrackPage key={route.artist + "/" + route.track} artist={route.artist} track={route.track} />}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
