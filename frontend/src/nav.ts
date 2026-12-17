// Hash routes, so the browser's back button and bookmarks work:
//   #/  #/ask?q=…  #/saved  #/library  #/artist/<name>  #/track/<artist>/<track>
export type Route =
  | { page: "home" }
  | { page: "ask"; q: string | null }
  | { page: "saved" }
  | { page: "library" }
  | { page: "artist"; name: string }
  | { page: "track"; artist: string; track: string };

export function parseRoute(hash: string): Route {
  const [path, query] = hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  switch (parts[0]) {
    case "ask": return { page: "ask", q: new URLSearchParams(query ?? "").get("q") };
    case "saved": return { page: "saved" };
    case "library": return { page: "library" };
    case "artist": if (parts[1]) return { page: "artist", name: parts[1] }; break;
    case "track": if (parts[1] && parts[2]) return { page: "track", artist: parts[1], track: parts[2] }; break;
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
  track: (artist: string, track: string) => `#/track/${enc(artist)}/${enc(track)}`,
};
export const go = (h: string) => { location.hash = h; };
