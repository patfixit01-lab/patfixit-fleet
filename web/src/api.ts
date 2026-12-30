export type Role = "viewer" | "operator" | "admin";
export interface Me { username: string; role: Role; stage: "password" | "full"; csrf: string; code_ready: boolean; sees_nothing: boolean }
export interface Customer { id: number; name: string; servers: number }
export interface User {
  id: number; username: string; role: Role; status: "pending" | "active" | "disabled";
  code_ready: boolean; created_at: string; self: boolean; all_customers: boolean; customers: number[];
}
export interface Delivery { channel: string; problem: string; since: string }
export interface Overview {
  version: string; accounts_waiting: number | null;
  backup: { on: boolean; problem: string | null; good_at: string | null; copied: boolean } | null;  // null: not an admin
  certificate: { ends_at: string | null; problem: string | null } | null;
  delivery: Delivery[] | null;  // channels that did not take the last message
  servers: { total: number; online: number; containers_running: number | null; containers_total: number | null;
    problems: number | null; waiting: number | null };
}
export interface Problem { level: "critical" | "warning" | "info"; text: string; key: string; action?: string; target?: string }  // action: what can solve it
export interface Report {
  state: string; fault: string; exit_code: number; oom: boolean; started_at: string; finished_at: string; created_at: string; image: string; restarts: number; policy: string;
  memory_limit: number; health: string; failing: number; checks: { at: string; exit: number; text: string }[]; ports: string[]; unit: string;
  scope: Record<string, string>; engine: Record<string, string>; journal: string; events: string; processes: string; logs: string;
}
export interface System {
  hostname: string; os: string; kernel: string; arch: string; model: string; uptime: number; cores: number; load: number;
  cpu: number | null; memory: number | null; memory_total: number; memory_used: number; swap_total: number; swap_used: number;
  disk: number | null; disks: { mount: string; total: number; used: number; free: number; percent: number | null }[];
  failed_services: string[] | null; temperature: number | null; rx: number | null; tx: number | null;
}
export interface Host {
  id: number; name: string; address: string; status: "waiting" | "active" | "blocked"; online: boolean; control: boolean; customer: string; seen_at: string | null; agent: number | null; platform: "linux" | "windows";
  error: string; problems: Problem[]; system: System | null; docker: string | null; containers_total: number | null;
  containers_running: number | null; fingerprint?: string; created_at?: string;
}
export interface Container {
  name: string; image: string; state: string; health: string; restarts: number; exit_code: number;
  project: string; ports: string; cpu: number | null; memory: number | null;
}
export interface Service { name: string; description: string; ports: number[] }
export interface Unit { name: string; description: string; active: string; sub: string; safe: boolean }
/** A container, or an app outside Docker, on any server. */
export interface Running extends Container {
  kind: "container" | "service"; host_id: number; host: string; address: string; customer: string; control: boolean; online: boolean; agent: number; platform: "linux" | "windows";
  product: string; app: string; hint: string; notes: string; database: boolean;  // app: its name in the catalog of patfixit.sh
}
export type Said = { kind: "output"; text: string; exit: number | null } | { kind: "action"; action: string; target: string; label: string };
export interface HostDetails extends Host { containers: Container[]; services: Service[]; containers_at: string | null; ssh: { termix: string; port: number; desktop: string } }
export interface Action { action: string; label: string; target: "" | "container" | "app" | "service"; code: boolean; effect: string; windows: boolean; since: number }
export interface Operation {
  id: string; host_id: number; host: string; action: string; label: string; target: string; by: string;
  status: "queued" | "running" | "succeeded" | "failed" | "unknown"; note: string; batch: string; created_at: string; finished_at: string | null; output?: string;
}
/** Several apps in one request: each one was started, or says why not. */
export type Answered = Operation | { host_id: number; target: string; error: string };
export interface AppList { engine: string; apps: { name: string; category: string; description: string; deployed: boolean; port: number | null; hint: string; notes: string; database: boolean }[] }
export interface Discovery {
  policy: { enabled: boolean; minutes: number; onboarding: "ask" | "auto"; notify: boolean; exclude: string[] };
  at: string | null; errors: Record<string, string>; scanning: boolean; counts: Record<string, number>; modules: string[];
  unreviewed: number; available: number; unhealthy: number;
}
export interface Change { id: number; at: string; host_id: number | null; host: string; change: "baseline" | "new" | "back" | "gone" | "changed"; kind: string; what: string; name: string; detail: string; reviewed_by: string }
export type Health = "" | "new" | "ok" | "bad" | "gone";
export interface Integration {
  item_id: number; id: number | null; host_id: number; host: string; name: string; kind: string; product: string; key: string; version: string; modules: string[];
  state: "installed" | "available" | "unsupported" | "ignored"; gone: boolean; health: Health; note: string; checked_at: string | null; approved_by: string; approved_at: string | null;
  address: string; already: boolean; access: string; api: string; depends: string[]; project: string; source: string; twice: boolean;
  advice: { what: string; on: boolean; text: string }[];
}
export interface InventoryItem {
  id: number; host_id: number | null; host: string; kind: string; what: string; name: string; product: string; modules: string[]; data: Record<string, unknown>;
  first_seen: string; last_seen: string; gone_at: string | null; ignored: boolean; health: Health; integration_id: number | null; note: string; port: number | null;
}
export interface Token { id: number; name: string; scope: "read" | "control"; by: string; created_at: string; expires_at: string; used_at: string | null }
export interface Entry { id: number; at: string; actor: string; ip: string; action: string; target: string; result: string }
export interface Device { id: number; ip: string; user_agent: string; last_seen_at: string; current: boolean }

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) { super(message); }
}

let csrf = "";
let onLoggedOut: () => void = () => undefined;
export const whenLoggedOut = (f: () => void) => { onLoggedOut = f; };

/** background: the page asks by itself. Such requests do not count as using Fleet, so a forgotten session still ends. */
export async function api<T>(method: string, path: string, body?: unknown, background = false): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api/v1${path}`, {
      method,
      headers: { "X-Fleet": "1", "X-CSRF-Token": csrf, ...(background ? { "X-Background": "1" } : {}), ...(body ? { "Content-Type": "application/json" } : {}) },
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
