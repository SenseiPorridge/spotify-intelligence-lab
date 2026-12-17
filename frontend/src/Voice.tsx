import { useEffect, useRef, useState } from "react";
import {
  browserState, getVoicePref, installBrowserVoice, listenInBrowser, listenOnPc, onVoicePref, setVoicePref, tidyTranscript,
  voiceInfo, type BrowserState, type Listening, type VoicePref,
} from "./voiceEngine";

type Phase = "idle" | "listening" | "reading";

export function useVoicePref(): VoicePref {
  const [p, setP] = useState(getVoicePref());
  useEffect(() => onVoicePref(() => setP(getVoicePref())), []);
  return p;
}

/** Microphone button for the Ask bar. Off by default: the first press explains the options instead of listening. */
export function VoiceButton({ disabled, onPartial, onText }: { disabled: boolean; onPartial: (t: string) => void; onText: (t: string) => void }) {
  const pref = useVoicePref();
  const [phase, setPhase] = useState<Phase>("idle");
  const [setup, setSetup] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const live = useRef<Listening | null>(null);
  const hints = useRef<string[] | null>(null);

  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { live.current?.cancel(); setSetup(false); } };
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("keydown", esc); live.current?.cancel(); };
  }, []);

  const start = async () => {
    setErr(null);
    try {
      let l: Listening;
      if (pref === "browser") {
        const b = await browserState();
        if (b.state !== "available") { setSetup(true); return; }
        if (hints.current === null) hints.current = await voiceInfo().then((v) => v.hints).catch(() => []);
        l = listenInBrowser(b.lang, hints.current, onPartial);
      } else {
        // The recording ends by itself after a pause; then Whisper reads it.
        l = listenOnPc(setLevel, () => setPhase("reading"));
      }
      live.current = l;
      setPhase("listening");
      const raw = await l.done;
      live.current = null;
      setPhase(pref === "browser" && raw ? "reading" : "idle");
      const text = pref === "browser" && raw ? await tidyTranscript(raw) : raw;
      setPhase("idle");
      if (text) onText(text);
      else { onPartial(""); setErr("I didn't catch that. Press the microphone and try again."); }
    } catch (e) {
      live.current = null;
      setPhase("idle");
      onPartial("");
      setErr(String(e instanceof Error ? e.message : e).replace(/^Error: /, ""));
    }
  };

  const press = () => {
    if (pref === "off") { setSetup(!setup); return; }
    if (phase === "listening") { live.current?.stop(); return; }
    if (phase === "idle") start();
  };

  const label = pref === "off" ? "Ask with your voice (set up)" : phase === "listening" ? "Stop listening" : "Ask with your voice";
  return (
    <>
      <button type="button" className={`mic ${phase}`} aria-label={label} title={label} aria-pressed={phase === "listening"}
        aria-expanded={pref === "off" ? setup : undefined} disabled={(disabled && phase === "idle") || phase === "reading"} onClick={press}
        style={phase === "listening" && pref === "pc" ? { boxShadow: `0 0 0 ${2 + Math.round(level * 8)}px #eb626355` } : undefined}>
        {phase === "reading" ? <span className="spinner" aria-hidden="true" /> : <MicIcon />}
      </button>
      {(phase !== "idle" || err) && (
        <div className={`voicehint ${err ? "bad" : ""}`} role="status" aria-live="polite">
          {err ? <>{err} <button type="button" className="link" onClick={() => setErr(null)}>Dismiss</button></>
            : phase === "listening" ? "Listening… ask your question, then pause. Press the microphone to stop, Esc to cancel."
            : "Reading your question on this PC…"}
        </div>
      )}
      {setup && (
        <div className="voicepop card" role="dialog" aria-label="Voice questions">
          <VoiceSetup onChosen={() => setSetup(false)} />
        </div>
      )}
    </>
  );
}

function MicIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="2" width="6" height="12" rx="3" /><path d="M5 10a7 7 0 0 0 14 0" /><path d="M12 17v4" /><path d="M8 21h8" />
    </svg>
  );
}

const BROWSER_TEXT: Record<BrowserState, string> = {
  available: "Ready. Your browser turns speech into text on this PC.",
  downloadable: "Your browser can do this on this PC after a one-time, free download of its speech pack.",
  downloading: "Your browser is downloading its speech pack…",
  unavailable: "Your browser has no on-device speech pack for your language yet.",
  unsupported: "This browser can't turn speech into text on your PC (only in the cloud, which this app never uses). Recent Chrome or Edge can.",
};

/** Choose how voice questions are heard. Used under the microphone and on the Data Library page. */
export function VoiceSetup({ onChosen }: { onChosen?: () => void }) {
  const pref = useVoicePref();
  const [b, setB] = useState<{ state: BrowserState; lang: string } | null>(null);
  const [pc, setPc] = useState<{ enabled: boolean; installed?: boolean; model?: string; device?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const load = () => {
    browserState().then(setB).catch(() => setB({ state: "unsupported", lang: "en-GB" }));
    voiceInfo().then((v) => setPc(v.pc)).catch(() => setPc({ enabled: false }));
  };
  useEffect(load, []);
  const pcReady = !!pc?.enabled && !!pc?.installed;
  const choose = (v: VoicePref) => { setVoicePref(v); setMsg(null); if (v !== "off") onChosen?.(); };
  const download = async () => {
    if (!b) return;
    setBusy(true); setMsg(null);
    const ok = await installBrowserVoice(b.lang);
    setBusy(false);
    setMsg(ok ? null : "The download didn't finish. Try again later.");
    load();
  };

  return (
    <div className="voicesetup">
      <h2>Voice questions (optional)</h2>
      <p className="note">Press the microphone and ask out loud. Speech is turned into text on this PC, free, and nothing is
        sent anywhere. The text goes into the Ask box like a typed question, so every number still comes from the exact
        stats engine. Check the words and the chips before trusting an answer.</p>
      <div className="voiceopts">
        <div className={`voiceopt ${pref === "browser" ? "on" : ""}`}>
          <b>In this browser</b>
          <p>{b ? BROWSER_TEXT[b.state] : "Checking…"}</p>
          {b?.state === "available" && pref !== "browser" && <button type="button" onClick={() => choose("browser")}>Use this</button>}
          {b?.state === "downloadable" && <button type="button" disabled={busy} onClick={download}>{busy ? "Downloading…" : "Download speech pack"}</button>}
          {b?.state === "downloading" && <button type="button" className="ghost" onClick={load}>Check again</button>}
          {pref === "browser" && <span className="pill">In use</span>}
        </div>
        <div className={`voiceopt ${pref === "pc" ? "on" : ""}`}>
          <b>Whisper on this PC</b>
          {pc === null ? <p>Checking…</p> : pcReady ? (
            <p>Ready: {pc.model} on the {pc.device === "cuda" ? "graphics card" : "processor"}. Best with artist names, works in any browser.</p>
          ) : pc.enabled ? (
            <div className="p">Turned on ({pc.model}) but not installed yet. Restart the app with start.ps1, or in PowerShell in the app folder run
              <pre>.venv\Scripts\python -m pip install -r backend\requirements-voice.txt</pre></div>
          ) : (
            <div className="p">Off. To use it, start the app from PowerShell with
              <pre>{'$env:SIL_VOICE_MODEL = "small.en"\npowershell -ExecutionPolicy Bypass -File .\\start.ps1'}</pre>
              The first question downloads the model once (about 480 MB).</div>
          )}
          {pcReady && pref !== "pc" && <button type="button" onClick={() => choose("pc")}>Use this</button>}
          {pref === "pc" && <span className="pill">In use</span>}
        </div>
      </div>
      {msg && <p className="note bad">{msg}</p>}
      {pref !== "off" && <button type="button" className="ghost" onClick={() => choose("off")}>Turn voice off</button>}
    </div>
  );
}
