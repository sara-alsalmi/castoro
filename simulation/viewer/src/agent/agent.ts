/**
 * Súndoq, the TAKWEEN AI agent: the single seam between the viewer and the MOC agent backend
 * (agent/server.py, one agent per sheet). Everything the UI needs goes through here.
 */

/** What the viewer is showing when the user asks something. */
export interface AgentContext {
  sheetId: string | null;
  selected: { kind: "node" | "edge"; id: string } | null;
  /** user overrides of valve / pump states (what-if) */
  valves: Record<string, "open" | "closed">;
  pumps: Record<string, "running" | "stopped">;
}

export interface AgentReply {
  text: string;
  /** false when the agent server could not be reached */
  connected: boolean;
  crId?: string | null;
  /** CR state: AWAITING_CONFIRMATION, AWAITING_DATA, CHECKED, APPROVED, REJECTED */
  state?: string | null;
  /** the data request card (JSON) when the agent asks for data */
  card?: unknown;
  /** display labels per card field id (short / long, English / Arabic) */
  fields?: Record<string, unknown>;
  /** long part of the reply (item list, bounds): shown collapsed */
  details?: string;
  /** quick | deep: which data round the card belongs to */
  stage?: string | null;
  /** items of the change area read with low confidence and not confirmed yet */
  lowConfidence?: LowConfidence[];
  /** stored / reference values the checks will use (S1, S2...), changeable before confirm */
  valuesUsed?: StoredValue[];
  /** this sheet has illustrative demo data */
  demoAvailable?: boolean;
  /** short structured rows: values, assumptions, checks, a missing-value question */
  extra?: ReplyExtra;
  /** graph ids of the open change request (affected area, changed items): highlighted in 3D; null when closed */
  area?: CrArea | null;
  /** an approval wrote a new graph version: the twin loads it */
  graphUpdated?: boolean;
}

/** One value the checks will use, one short line (full source in Details and the report). */
export interface ValueRow { sids: string[]; label: string; from: string | null; value: string; unit: string; source: string; assumption: boolean; full: string[]; prefill: string }
/** An assumption the engineer can change with one click. */
export interface AssumptionRow { key: string; text: string; action: string; action_label: string }
/** One check, one line: name, verdict, short reason. */
export interface CheckRow { id: string; name: string; item: string; verdict: string; verdict_label: string; reason: string; source?: string; what_if: string | null }
/** A value missing from the request (the new size): asked in a small card, never assumed. */
export interface AskRow { field: string; label: string; unit: string; choices: string[]; source: string; resend: string; suffix: string }
export interface ReplyExtra { values?: ValueRow[]; assumptions?: AssumptionRow[]; checks?: CheckRow[]; ask?: AskRow; hint?: string; next?: string }

export interface LowConfidence { kind: "node" | "edge"; id: string; field: string; group: string; label: string; read: string; confidence: number }
export interface StoredValue { sid: string; key: string; item: string; value: unknown; unit: string; source: string }

/** Language of the Súndoq panel; the agent replies in it. */
export type AgentLang = "en" | "ar";

export interface AgentHealth { ok: boolean; mode: "claude" | "offline"; model: string | null; thresholds?: { review_below: number; needs_review_below: number }; stt?: "whisper" | "fake" | "none" }

import { API_BASE } from "./base";

/** The MOC agent server (python -m agent.server): proxied by the Vite dev server, or VITE_API_URL when hosted. */
const API = `${API_BASE}/api/agent`;

const OFFLINE_TEXT: Record<AgentLang, string> = {
  en: "I can't reach the agent server. Start it with: python -m agent.server (npm run dev starts it too).",
  ar: "لا أستطيع الوصول إلى خادم الوكيل. شغّله بالأمر: python -m agent.server (أو npm run dev).",
};

/** Is the agent server up, and is it running on Claude or offline (rule-based)? null = not reachable. */
export async function agentHealth(): Promise<AgentHealth | null> {
  try {
    const r = await fetch(`${API}/health`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as AgentHealth) : null;
  } catch {
    return null;
  }
}

/** Screening report of one change request (markdown), or null. */
export async function agentReport(crId: string): Promise<string | null> {
  try {
    const r = await fetch(`${API}/report?cr=${encodeURIComponent(crId)}`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as { text: string }).text : null;
  } catch {
    return null;
  }
}

/** Example requests built by the agent from this sheet's own graph. */
export async function agentSuggestions(sheetId: string, lang: AgentLang = "en"): Promise<string[]> {
  try {
    const r = await fetch(`${API}/suggest?sheet_id=${encodeURIComponent(sheetId)}&lang=${lang}`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as { suggestions: string[] }).suggestions : [];
  } catch {
    return [];
  }
}

export interface CrArea { nodes: string[]; edges: string[]; changed_nodes: string[]; changed_edges: string[] }

/** The graph the agent works on (latest saved version: approved changes and review fixes), or null if offline. */
export async function agentGraph(sheetId: string): Promise<unknown | null> {
  try {
    const r = await fetch(`${API}/graph?sheet_id=${encodeURIComponent(sheetId)}`, { cache: "no-store" });
    if (!r.ok) return null;
    const body = (await r.json()) as { graph?: unknown };
    return body.graph ?? null;
  } catch {
    return null;
  }
}

/** Send one engineer message to the agent for the sheet on screen. */
export async function askAgent(message: string, context: AgentContext, lang: AgentLang = "en"): Promise<AgentReply> {
  if (!context.sheetId) return { text: lang === "ar" ? "افتح لوحة أولا." : "Open a sheet first, then ask me about it.", connected: true };
  try {
    const r = await fetch(`${API}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sheet_id: context.sheetId, message, lang, context }),
    });
    const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
    // an error without our JSON body comes from the dev proxy: the agent server is down
    if (!r.ok) return body.error ? { text: String(body.error), connected: true } : { text: OFFLINE_TEXT[lang], connected: false };
    return {
      text: String(body.text ?? ""), connected: true, crId: body.cr_id as string | null, state: body.state as string | null,
      card: body.card, fields: (body.fields as Record<string, unknown>) ?? {},
      details: (body.details as string) ?? "", stage: (body.stage as string | null) ?? null,
      lowConfidence: (body.low_confidence as LowConfidence[]) ?? [], valuesUsed: (body.values_used as StoredValue[]) ?? [],
      demoAvailable: !!body.demo_available, extra: (body.extra as ReplyExtra) ?? {},
      area: (body.area as CrArea | null) ?? null, graphUpdated: !!body.graph_updated,
    };
  } catch {
    return { text: OFFLINE_TEXT[lang], connected: false };
  }
}

/** One drawing-review action (Review mode). */
export interface ReviewFix { kind: "node" | "edge"; id: string; field: string; action: "correct" | "fix" | "undo"; value?: unknown }
export interface ReviewResult { ok: boolean; version: string; graph: unknown; low_count: number; entries: unknown[] }

/** Apply review actions; the agent logs them and writes a new graph version (never the original file). */
export async function postReview(sheetId: string, fixes: ReviewFix[]): Promise<ReviewResult> {
  let r: Response;
  try {
    r = await fetch(`${API}/review`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sheet_id: sheetId, fixes }) });
  } catch {
    throw new Error("The agent server is not running: review fixes are saved by it (python -m agent.server).");
  }
  const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  if (!r.ok) throw new Error(String(body.error ?? "The agent server is not running: review fixes are saved by it (python -m agent.server)."));
  return body as unknown as ReviewResult;
}

/** Voice: transcript prepared by the agent (numbers, units and tags normalised; unmatched tags listed). */
export interface VoiceText { raw: string; text: string; unknown: { token: string; suggestions: string[] }[]; backend?: string }

/** Send a recording to the agent server (local Whisper). Throws "no-backend" when the server has none. */
export async function transcribe(sheetId: string, audio: Blob, lang: AgentLang): Promise<VoiceText> {
  const r = await fetch(`${API}/transcribe?sheet_id=${encodeURIComponent(sheetId)}&lang=${lang}`, {
    method: "POST", headers: { "Content-Type": audio.type.split(";")[0] || "audio/webm" }, body: audio,
  });
  const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  if (r.status === 503) throw new Error("no-backend");
  if (!r.ok) throw new Error(String(body.error ?? "transcription failed"));
  return body as unknown as VoiceText;
}

/** Normalise text heard by the browser's own speech recognition (same rules as the server transcript). */
export async function normalizeSpoken(sheetId: string, text: string): Promise<VoiceText> {
  try {
    const r = await fetch(`${API}/normalize`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sheet_id: sheetId, text }) });
    if (r.ok) return (await r.json()) as VoiceText;
  } catch { /* server down: keep the text as heard */ }
  return { raw: text, text, unknown: [] };
}

/** Plant data form: the values the core checks need, filled once per sheet (stored by the agent). */
export interface PlantField {
  field_id: string; item_tag: string; field: string; label: string; unit: string;
  input_type: "number" | "choice" | "text"; choices: string[] | null; format: string | null;
  range: { min: number | null; max: number | null } | null;
  stored: { value: string | number; unit: string | null; by: string | null; at: string } | null;
}
export interface PlantForm { plant: string; fields: PlantField[]; filled: number; total: number; saved?: number; errors?: Record<string, string> }

export async function plantForm(sheetId: string, lang: AgentLang): Promise<PlantForm | null> {
  try {
    const r = await fetch(`${API}/plant?sheet_id=${encodeURIComponent(sheetId)}&lang=${lang}`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as PlantForm) : null;
  } catch {
    return null;
  }
}

export async function savePlant(sheetId: string, answers: Record<string, string>, lang: AgentLang): Promise<PlantForm | null> {
  try {
    const r = await fetch(`${API}/plant`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sheet_id: sheetId, lang, answers }) });
    return r.ok ? ((await r.json()) as PlantForm) : null;
  } catch {
    return null;
  }
}
