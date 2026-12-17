// Optional voice questions. Speech is turned into text on this device only, then asked like typed text.
//
// Two free ways to listen, both on the user's own machine:
//  - "browser": Chrome/Edge on-device speech recognition (SpeechRecognition with processLocally).
//    The cloud version of the Web Speech API is never used: if the browser can't promise on-device
//    processing, this option is unavailable.
//  - "pc": the app's own Whisper model on this PC (backend/sil/voice.py, needs SIL_VOICE_MODEL).
// Off by default. Nothing listens until the user turns voice on and presses the microphone.

export type VoiceEngine = "browser" | "pc";
export type VoicePref = "off" | VoiceEngine;
export type BrowserState = "available" | "downloadable" | "downloading" | "unavailable" | "unsupported";

const KEY = "sil.voice";
const EVENT = "sil-voice-pref";

export function getVoicePref(): VoicePref {
  const v = localStorage.getItem(KEY);
  return v === "browser" || v === "pc" ? v : "off";
}

export function setVoicePref(v: VoicePref) {
  if (v === "off") localStorage.removeItem(KEY); else localStorage.setItem(KEY, v);
  window.dispatchEvent(new Event(EVENT));
}

export function onVoicePref(fn: () => void): () => void {
  window.addEventListener(EVENT, fn);
  window.addEventListener("storage", fn);
  return () => { window.removeEventListener(EVENT, fn); window.removeEventListener("storage", fn); };
}

const SR = (): any => (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition;

/** Languages to try for on-device recognition: the browser's own first, then plain English. */
export function voiceLangs(): string[] {
  const own = navigator.language || "en-GB";
  return Array.from(new Set([own, own.startsWith("en") ? "en-US" : own]));
}

/** Can this browser recognise speech on the device itself (no cloud)? Returns the best language too. */
export async function browserState(): Promise<{ state: BrowserState; lang: string }> {
  const C = SR();
  if (!C || typeof C.available !== "function") return { state: "unsupported", lang: voiceLangs()[0] };
  const order: BrowserState[] = ["available", "downloading", "downloadable", "unavailable"];
  let best: { state: BrowserState; lang: string } = { state: "unavailable", lang: voiceLangs()[0] };
  for (const lang of voiceLangs()) {
    try {
      const s = (await C.available({ langs: [lang], processLocally: true })) as BrowserState;
      if (order.indexOf(s) < order.indexOf(best.state)) best = { state: s, lang };
    } catch { /* bad tag or not allowed: try the next */ }
  }
  return best;
}

/** Download the browser's on-device language pack (one time, free, done by the browser). */
export async function installBrowserVoice(lang: string): Promise<boolean> {
  const C = SR();
  if (!C || typeof C.install !== "function") return false;
  try { return !!(await C.install({ langs: [lang], processLocally: true })); } catch { return false; }
}

export interface Listening {
  done: Promise<string>;   // final transcript ("" if nothing was heard)
  stop: () => void;        // stop listening and use what was heard so far
  cancel: () => void;      // stop and throw it away
}

/** Listen once with the browser's on-device recogniser. onPartial gets the words as they come. */
export function listenInBrowser(lang: string, hints: string[], onPartial: (t: string) => void): Listening {
  const C = SR();
  const r = new C();
  r.lang = lang;
  r.processLocally = true;
  if (r.processLocally !== true) throw new Error("This browser can't promise to keep speech on your PC, so it isn't used.");
  r.interimResults = true;
  r.continuous = false;
  r.maxAlternatives = 1;
  const Phrase = (window as any).SpeechRecognitionPhrase;
  if (Phrase && hints.length && "phrases" in r) {
    try { r.phrases = hints.map((h) => new Phrase(h, 3.0)); } catch { /* biasing is a nice-to-have */ }
  }
  let finalText = "", last = "", cancelled = false;
  const done = new Promise<string>((resolve, reject) => {
    r.onresult = (e: any) => {
      let interim = "";
      finalText = "";
      for (let i = 0; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) finalText += t; else interim += t;
      }
      last = (finalText + interim).trim();
      onPartial(last);
    };
    r.onerror = (e: any) => {
      if (e.error === "aborted" || e.error === "no-speech") return;
      const why: Record<string, string> = {
        "not-allowed": "Microphone access was blocked. Allow it in the browser's address bar and try again.",
        "audio-capture": "No microphone was found.",
        "language-not-supported": "This language isn't installed for on-device speech yet.",
        "network": "On-device speech isn't ready in this browser.",
      };
      reject(new Error(why[e.error] ?? `Speech recognition stopped (${e.error}).`));
    };
    r.onend = () => resolve(cancelled ? "" : (finalText.trim() || last));
  });
  r.start();
  return { done, stop: () => r.stop(), cancel: () => { cancelled = true; r.abort(); } };
}

/** Record with the microphone, stop after a pause in speech, then let Whisper on this PC read it. */
export function listenOnPc(onLevel: (level: number) => void, onReading: () => void): Listening {
  let stopNow: () => void = () => {};
  let cancelled = false;
  const done = (async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const ctx = new AudioContext();
    const src = ctx.createMediaStreamSource(stream);
    const an = ctx.createAnalyser();
    an.fftSize = 1024;
    src.connect(an);
    const buf = new Uint8Array(an.fftSize);
    const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t));
    const rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    const chunks: Blob[] = [];
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    const stopped = new Promise<void>((res) => { rec.onstop = () => res(); });
    rec.start(250);
    const t0 = performance.now();
    let heard = false, lastLoud = t0, timer = 0;
    const finish = () => { if (rec.state !== "inactive") rec.stop(); };
    stopNow = finish;
    if (cancelled) finish();
    const tick = () => {
      an.getByteTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += ((v - 128) / 128) ** 2;
      const rms = Math.sqrt(sum / buf.length);
      onLevel(Math.min(1, rms * 8));
      const now = performance.now();
      if (rms > 0.04) { heard = true; lastLoud = now; }
      const quietFor = now - lastLoud;
      if ((heard && quietFor > 1300) || (!heard && now - t0 > 8000) || now - t0 > 20000) return finish();
      timer = requestAnimationFrame(tick);
    };
    timer = requestAnimationFrame(tick);
    await stopped;
    cancelAnimationFrame(timer);
    stream.getTracks().forEach((t) => t.stop());
    ctx.close();
    onLevel(0);
    if (cancelled || !heard) return "";
    onReading();
    const fd = new FormData();
    fd.append("audio", new Blob(chunks, { type: rec.mimeType || "audio/webm" }), "question.webm");
    const res = await fetch("/api/voice/transcribe", { method: "POST", body: fd });
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try { msg = (await res.json()).detail ?? msg; } catch { /* keep status */ }
      throw new Error(msg);
    }
    return ((await res.json()).text as string) ?? "";
  })();
  return { done, stop: () => stopNow(), cancel: () => { cancelled = true; stopNow(); } };
}

export async function tidyTranscript(text: string): Promise<string> {
  try {
    const r = await fetch("/api/voice/tidy", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    return r.ok ? (await r.json()).text : text;
  } catch { return text; }
}

export async function voiceInfo(): Promise<{ pc: { enabled: boolean; installed?: boolean; model?: string; device?: string }; hints: string[] }> {
  const r = await fetch("/api/voice");
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
}
