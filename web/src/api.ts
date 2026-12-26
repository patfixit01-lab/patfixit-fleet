export type Role = "viewer" | "operator" | "admin";
export interface Me { username: string; role: Role; stage: "password" | "full"; csrf: string; code_ready: boolean }
export interface User {
  id: number; username: string; role: Role; status: "pending" | "active" | "disabled";
  code_ready: boolean; created_at: string; self: boolean;
}
export interface Overview {
  version: string; servers: { connected: boolean; total: number | null; online: number | null };
  containers: number | null; alerts: number | null; backups: number | null; accounts_waiting: number | null;
}
export interface Entry { id: number; at: string; actor: string; ip: string; action: string; target: string; result: string }
export interface Device { id: number; ip: string; user_agent: string; last_seen_at: string; current: boolean }

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) { super(message); }
}

let csrf = "";
let onLoggedOut: () => void = () => undefined;
export const whenLoggedOut = (f: () => void) => { onLoggedOut = f; };

export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api/v1${path}`, {
      method,
      headers: { "X-Fleet": "1", "X-CSRF-Token": csrf, ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "offline", "Fleet doesn't answer. Check that you are on the same network or VPN.");
  }
  const data = r.status === 204 ? undefined : await r.json().catch(() => ({}));
  if (!r.ok) {
    if (data?.code === "login_required") onLoggedOut();
    throw new ApiError(r.status, data?.code ?? "error", data?.message ?? `The server answered with error ${r.status}.`);
  }
  if (data?.csrf) csrf = data.csrf;
  return data as T;
}
