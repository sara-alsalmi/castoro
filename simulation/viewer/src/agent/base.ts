/** Where the agent API lives. Empty in development (the Vite dev server proxies /api/agent to the local agent
 *  server); the hosted site sets VITE_API_URL at build time to the API's https address (no secrets: a URL only). */
export const API_BASE = String(import.meta.env.VITE_API_URL ?? "").trim().replace(/\/+$/, "");
