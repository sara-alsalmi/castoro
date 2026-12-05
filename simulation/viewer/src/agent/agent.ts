/**
 * Castor, the TAKWEEN AI agent: the single seam between the viewer and the (future) agent backend.
 * Everything the UI needs goes through here, so connecting the real agent (chat + voice) later only
 * replaces the bodies below.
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
  /** false while no backend is connected */
  connected: boolean;
}

/** Simulated latency of the placeholder reply (ms): long enough to show the thinking pose. */
const THINK_MS = 1100;

/** Ask the agent. Placeholder until the backend exists: always answers "not connected yet". */
export async function askAgent(message: string, context: AgentContext): Promise<AgentReply> {
  void message;
  void context;
  await new Promise((r) => setTimeout(r, THINK_MS));
  return { text: "I'm not connected yet. Coming soon.", connected: false };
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
