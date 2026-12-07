import { useCallback, useEffect, useRef, useState } from "react";
import { normalizeSpoken, transcribe, type AgentLang, type VoiceText } from "../agent/agent";

/** Where the words come from: Whisper on this computer (agent server) or the browser's speech recognition. */
export type VoiceBackend = "server" | "browser" | "none";
export type VoicePhase = "idle" | "recording" | "transcribing";
export type VoiceError = "denied" | "unavailable" | "nothing" | "failed" | null;

interface SR {
  lang: string; continuous: boolean; interimResults: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null; onend: (() => void) | null;
  start(): void; stop(): void; abort(): void;
}
type SRCtor = new () => SR;

function browserSR(): SRCtor | null {
  const w = window as unknown as { SpeechRecognition?: SRCtor; webkitSpeechRecognition?: SRCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/** Development only (?fakeMic=1): a synthetic tone instead of the microphone, so the recording path can be
 *  tested without a microphone. Never active in a production build. */
function fakeMicStream(): MediaStream | null {
  if (!import.meta.env.DEV || !new URLSearchParams(location.search).has("fakeMic")) return null;
  const ctx = new AudioContext();
  const osc = ctx.createOscillator();
  const dst = ctx.createMediaStreamDestination();
  osc.frequency.value = 440;
  osc.connect(dst);
  osc.start();
  return dst.stream;
}

/**
 * Voice input for Castor: press to record (tap = start/stop, hold = talk while held), Esc cancels.
 * The microphone is asked for only when the engineer presses the button. The result goes back as text for
 * the input box; it is never sent by itself.
 */
export function useVoice(opts: { sheetId: string | null; lang: AgentLang; serverStt: boolean; onText: (v: VoiceText) => void }) {
  const [phase, setPhase] = useState<VoicePhase>("idle");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<VoiceError>(null);
  const rec = useRef<MediaRecorder | null>(null);
  const sr = useRef<SR | null>(null);
  const chunks = useRef<Blob[]>([]);
  const cancelled = useRef(false);
  const t0 = useRef(0);
  const tick = useRef<number | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const optsRef = useRef(opts);
  optsRef.current = opts;

  const backend: VoiceBackend = opts.serverStt && typeof MediaRecorder !== "undefined" ? "server"
    : browserSR() ? "browser" : opts.serverStt ? "server" : "none";

  const stopTick = () => { if (tick.current) window.clearInterval(tick.current); tick.current = null; };
  const release = () => { stream.current?.getTracks().forEach((tr) => tr.stop()); stream.current = null; };

  const start = useCallback(async () => {
    if (phase !== "idle" || !optsRef.current.sheetId) return;
    setError(null);
    cancelled.current = false;
    if (backend === "none") { setError("unavailable"); return; }
    if (backend === "browser") {
      const Ctor = browserSR()!;
      const r = new Ctor();
      r.lang = optsRef.current.lang === "ar" ? "ar-SA" : "en-US";
      r.continuous = true;
      r.interimResults = false;
      let heard = "";
      r.onresult = (e) => {
        for (let i = 0; i < e.results.length; i++) if (e.results[i].isFinal) heard += e.results[i][0].transcript + " ";
      };
      r.onerror = (e) => { setError(e.error === "not-allowed" || e.error === "service-not-allowed" ? "denied" : e.error === "no-speech" ? "nothing" : "failed"); };
      r.onend = () => {
        stopTick();
        sr.current = null;
        if (cancelled.current || !heard.trim()) { setPhase("idle"); if (!cancelled.current && !heard.trim()) setError((x) => x ?? "nothing"); return; }
        setPhase("transcribing");
        void normalizeSpoken(optsRef.current.sheetId!, heard.trim()).then((v) => { setPhase("idle"); optsRef.current.onText(v); });
      };
      sr.current = r;
      try { r.start(); } catch { setError("failed"); return; }
    } else {
      let s = fakeMicStream();
      if (!s) {
        try {
          s = await navigator.mediaDevices.getUserMedia({ audio: true });
        } catch (exc) {
          const name = (exc as { name?: string }).name;
          setError(name === "NotAllowedError" || name === "SecurityError" ? "denied" : "unavailable");
          return;
        }
      }
      stream.current = s;
      chunks.current = [];
      const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg"].find((m) => MediaRecorder.isTypeSupported(m)) ?? "";
      const m = new MediaRecorder(s, mime ? { mimeType: mime } : undefined);
      m.ondataavailable = (e) => { if (e.data.size) chunks.current.push(e.data); };
      m.onstop = () => {
        stopTick();
        release();
        rec.current = null;
        if (cancelled.current) { setPhase("idle"); return; }
        const blob = new Blob(chunks.current, { type: m.mimeType || "audio/webm" });
        if (!blob.size) { setPhase("idle"); setError("nothing"); return; }
        setPhase("transcribing");
        transcribe(optsRef.current.sheetId!, blob, optsRef.current.lang)
          .then((v) => { setPhase("idle"); if (!v.text.trim()) setError("nothing"); else optsRef.current.onText(v); })
          .catch(() => { setPhase("idle"); setError("failed"); });
      };
      rec.current = m;
      m.start(250);
    }
    t0.current = performance.now();
    setElapsed(0);
    setPhase("recording");
    tick.current = window.setInterval(() => setElapsed(Math.floor((performance.now() - t0.current) / 1000)), 250);
  }, [phase, backend]);

  const stop = useCallback(() => {
    if (rec.current && rec.current.state !== "inactive") rec.current.stop();
    else if (sr.current) sr.current.stop();
  }, []);

  const cancel = useCallback(() => {
    cancelled.current = true;
    if (rec.current && rec.current.state !== "inactive") rec.current.stop();
    else if (sr.current) sr.current.abort();
    stopTick();
    release();
    setPhase("idle");
  }, []);

  useEffect(() => () => { cancelled.current = true; rec.current?.state === "recording" && rec.current.stop(); sr.current?.abort(); stopTick(); release(); }, []);

  return { phase, elapsed, error, backend, start, stop, cancel, clearError: () => setError(null) };
}
