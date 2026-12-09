/** Uploaded drawings kept by the agent server (agent/store): history per browser session, soft delete. */
import { API_BASE } from "./base";

export interface Upload {
  id: string;
  name: string;
  original_name: string;
  content_type: string;
  kind: "png" | "jpg" | "pdf";
  size: number;
  sha256: string;
  width: number | null;
  height: number | null;
  pages: number | null;
  status: "processing" | "ready" | "failed";
  error: "models_not_connected" | "model_error" | null;
  sheet_id: string | null;
  versions: number;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  duplicate?: boolean;
}

const API = `${API_BASE}/api/agent/uploads`;
const KEY = "castoro.session";

/** Anonymous id of this browser (no accounts yet): it scopes the upload history. */
export function sessionId(): string {
  // ?session=<id> moves "My drawings" to another browser (the id is in the first browser's localStorage)
  const fromUrl = new URLSearchParams(location.search).get("session");
  if (fromUrl && /^[A-Za-z0-9_-]{8,64}$/.test(fromUrl)) localStorage.setItem(KEY, fromUrl);
  let s = localStorage.getItem(KEY);
  if (!s || !/^[A-Za-z0-9_-]{8,64}$/.test(s)) {
    s = crypto.randomUUID();
    localStorage.setItem(KEY, s);
  }
  return s;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch(`${API}${path}`, { cache: "no-store", ...init, headers: { "X-Castoro-Session": sessionId(), ...init.headers } });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((body as { error?: string }).error ?? `HTTP ${r.status}`);
  return body as T;
}

const post = (path: string, body: unknown = {}) =>
  call<{ upload: Upload }>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((b) => b.upload);

export const listUploads = (deleted = false) => call<{ uploads: Upload[] }>(deleted ? "?deleted=1" : "").then((b) => b.uploads);

export const sendUpload = (file: File) =>
  call<{ upload: Upload }>(`?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "Content-Type": file.type || "application/octet-stream" }, body: file }).then((b) => b.upload);

export const getUpload = (id: string) => call<{ upload: Upload }>(`/${id}`).then((b) => b.upload);
export const renameUpload = (id: string, name: string) => post(`/${id}/rename`, { name });
export const deleteUpload = (id: string) => post(`/${id}/delete`);
export const restoreUpload = (id: string) => post(`/${id}/restore`);
export const retryUpload = (id: string) => post(`/${id}/retry`);

/** The stored original (img src / download link; the session goes in the query since <img> sends no headers). */
export const uploadFileUrl = (id: string) => `${API}/${id}/file?s=${encodeURIComponent(sessionId())}`;

/** Tell the "My drawings" panel the list changed. */
export const UPLOADS_CHANGED = "castoro:uploads";
export const uploadsChanged = () => window.dispatchEvent(new Event(UPLOADS_CHANGED));
