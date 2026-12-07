/**
 * Castor, the TAKWEEN AI agent: the single seam between the viewer and the MOC agent backend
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
}

export interface LowConfidence { kind: "node" | "edge"; id: string; field: string; group: string; label: string; read: string; confidence: number }
export interface StoredValue { sid: string; key: string; item: string; value: unknown; unit: string; source: string }

/** Language of the Castor panel; the agent replies in it. */
export type AgentLang = "en" | "ar";

export interface AgentHealth { ok: boolean; mode: "claude" | "offline"; model: string | null; thresholds?: { review_below: number; needs_review_below: number } }

/** The MOC agent server (python -m agent.server), proxied by the Vite dev server. */
const API = "/api/agent";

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

/** Example requests built by the agent from this sheet's own graph. */
export async function agentSuggestions(sheetId: string, lang: AgentLang = "en"): Promise<string[]> {
  try {
    const r = await fetch(`${API}/suggest?sheet_id=${encodeURIComponent(sheetId)}&lang=${lang}`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as { suggestions: string[] }).suggestions : [];
  } catch {
    return [];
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
      demoAvailable: !!body.demo_available,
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

/** Voice input is not available yet. */
export const VOICE_AVAILABLE = false;

/** Start voice capture (stub). */
export async function startVoice(): Promise<void> {
  throw new Error("Voice coming soon");
}

/** Stop voice capture (stub). */
export function stopVoice(): void {
  /* nothing to stop yet */
}
