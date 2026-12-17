// Hash routes, so the browser's back button and bookmarks work:
//   #/  #/ask?q=…  #/saved  #/library  #/artist/<name>  #/track/<artist>/<track>
export type Route =
  | { page: "home" }
  | { page: "ask"; q: string | null }
  | { page: "saved" }
  | { page: "library" }
  | { page: "artist"; name: string }
  | { page: "track"; artist: string; track: string }
  | { page: "album"; artist: string; album: string }
  | { page: "top"; kind: string }
  | { page: "recap"; year: number | null }
  | { page: "periodrecap"; kind: "month" | "week"; key: string | null }
  | { page: "habits" }
  | { page: "history" }
  | { page: "insights" };

export function parseRoute(hash: string): Route {
  const [path, query] = hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  switch (parts[0]) {
    case "ask": return { page: "ask", q: new URLSearchParams(query ?? "").get("q") };
    case "saved": return { page: "saved" };
    case "library": return { page: "library" };
    case "artist": if (parts[1]) return { page: "artist", name: parts[1] }; break;
    case "track": if (parts[1] && parts[2]) return { page: "track", artist: parts[1], track: parts[2] }; break;
    case "album": if (parts[1] && parts[2]) return { page: "album", artist: parts[1], album: parts[2] }; break;
    case "top": return { page: "top", kind: ["artist", "track", "album"].includes(parts[1]) ? parts[1] : "artist" };
    case "recap": if (parts[1] === "month" || parts[1] === "week") return { page: "periodrecap", kind: parts[1], key: parts[2] ?? null };
      return { page: "recap", year: parts[1] && /^\d{4}$/.test(parts[1]) ? +parts[1] : null };
    case "habits": return { page: "habits" };
    case "history": return { page: "history" };
    case "insights": return { page: "insights" };
  }
  return { page: "home" };
}

const enc = encodeURIComponent;
export const href = {
  home: () => "#/",
  ask: (q?: string) => (q ? `#/ask?q=${enc(q)}` : "#/ask"),
  saved: () => "#/saved",
  library: () => "#/library",
  artist: (name: string) => `#/artist/${enc(name)}`,
  album: (artist: string, album: string) => `#/album/${enc(artist)}/${enc(album)}`,
  top: (kind = "artist") => `#/top/${kind}`,
  periodRecap: (kind: "month" | "week", key?: string) => (key ? `#/recap/${kind}/${key}` : `#/recap/${kind}`),
  recap: (year?: number) => (year ? `#/recap/${year}` : "#/recap"),
  habits: () => "#/habits",
  history: () => "#/history",
  insights: () => "#/insights",
  track: (artist: string, track: string) => `#/track/${enc(artist)}/${enc(track)}`,
};
export const go = (h: string) => { location.hash = h; };
