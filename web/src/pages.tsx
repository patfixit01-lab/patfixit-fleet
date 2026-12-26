import { type ReactNode, useState } from "react";
import { api, type Device, type Entry, type Me, type Overview, type Role, type User } from "./api";
import { Field, Form, message, Notice, useLoad, when } from "./ui";

const ROLE_HELP: Record<Role, string> = { viewer: "can look", operator: "can run approved actions", admin: "can do everything" };

function Tile({ label, value, note }: { label: string; value: number | null | undefined; note: string }) {
  const known = typeof value === "number";
  return (
    <div className="tile">
      <span>{label}</span>
      <strong className={known ? "" : "unknown"}>{known ? value : "Not connected"}</strong>
      <small>{note}</small>
    </div>
  );
}

export function OverviewPage({ me, go }: { me: Me; go: (p: string) => void }) {
  const { data, error } = useLoad<Overview>("/overview");
  return (
    <>
      <h1>Overview</h1>
      <Notice>{error}</Notice>
      {!!data?.accounts_waiting && (
        <div className="notice warn row">
          <span>{data.accounts_waiting === 1 ? "1 account is" : `${data.accounts_waiting} accounts are`} waiting for approval.</span>
          <button onClick={() => go("users")}>Review</button>
        </div>
      )}
      {data && (
        <>
          <div className="tiles">
            <Tile label="Servers online" value={data.servers.online} note="Joining servers comes in the next version" />
            <Tile label="Containers" value={data.containers} note="Needs a connected server" />
            <Tile label="Open alerts" value={data.alerts} note="Needs a connected server" />
            <Tile label="Backups checked" value={data.backups} note="Needs a connected server" />
          </div>
          <section className="empty">
            <h2>No servers yet</h2>
            <p>This version has the login, accounts and audit log. It can't connect to servers yet, so it shows no server
              numbers instead of zeros.</p>
            {me.role === "admin" && <p>What you can do now: approve accounts under Users, and check who logged in under Audit log.</p>}
          </section>
          <p className="dim">Fleet {data.version}</p>
        </>
      )}
    </>
  );
}

export function UsersPage() {
  const { data, error, reload } = useLoad<User[]>("/users");
  const settings = useLoad<{ signup: boolean }>("/settings");
  const [bad, setBad] = useState("");
  const [ask, setAsk] = useState<number>();
  const run = async (f: () => Promise<unknown>) => {
    setBad(""); setAsk(undefined);
    try { await f(); } catch (e) { setBad(message(e)); }
    await Promise.all([reload(), settings.reload()]);
  };
  const change = (u: User, body: object) => run(() => api("PATCH", `/users/${u.id}`, body));
  const waiting = data?.filter((u) => u.status === "pending") ?? [];
  const others = data?.filter((u) => u.status !== "pending") ?? [];
  return (
    <>
      <h1>Users</h1>
      <Notice>{error || bad}</Notice>
      {waiting.length > 0 && <h2>Waiting for approval</h2>}
      <ul className="list">{waiting.map((u) => <Waiting key={u.id} user={u}
        approve={(role) => change(u, { role, status: "active" })} refuse={() => run(() => api("DELETE", `/users/${u.id}`))} />)}</ul>
      {waiting.length > 0 && <h2>Accounts</h2>}
      <ul className="list">
        {others.map((u) => (
          <li key={u.id}>
            <div className="grow">
              <strong>{u.username}</strong>{u.self && " (you)"}
              <small>{u.status === "disabled" ? "Switched off" : u.code_ready ? "One-time code is set up" : "Has not logged in yet"}</small>
            </div>
            {u.self ? <span>{u.role}</span> : (
              <>
                <RolePicker value={u.role} label={`Role of ${u.username}`} onChange={(role) => change(u, { role })} />
                {u.status === "disabled" ? <button onClick={() => change(u, { status: "active" })}>Switch on</button>
                  : ask === u.id ? <button className="danger" onClick={() => change(u, { status: "disabled" })}>Really switch off</button>
                  : <button onClick={() => setAsk(u.id)}>Switch off</button>}
              </>
            )}
          </li>
        ))}
      </ul>
      {settings.data && (
        <label className="check"><input type="checkbox" checked={settings.data.signup}
          onChange={(e) => run(() => api("PATCH", "/settings", { signup: e.target.checked }))} />
          People on this network can request an account</label>
      )}
    </>
  );
}

function RolePicker({ value, onChange, label }: { value: Role; onChange: (r: Role) => void; label: string }) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as Role)}>
      {(Object.keys(ROLE_HELP) as Role[]).map((r) => <option key={r} value={r}>{r}: {ROLE_HELP[r]}</option>)}
    </select>
  );
}

function Waiting({ user, approve, refuse }: { user: User; approve: (r: Role) => void; refuse: () => void }) {
  const [role, setRole] = useState<Role>("viewer");
  return (
    <li>
      <div className="grow"><strong>{user.username}</strong><small>Asked on {when(user.created_at)}</small></div>
      <RolePicker value={role} label={`Role for ${user.username}`} onChange={setRole} />
      <button className="primary" onClick={() => approve(role)}>Approve</button>
      <button onClick={refuse}>Refuse</button>
    </li>
  );
}

const ACTIONS: Record<string, string> = {
  "login": "Login", "logout": "Logout", "setup": "First admin created", "setup.code": "Setup code made on the server",
  "totp.setup": "Authenticator set up", "account.request": "Asked for an account", "account.refuse": "Account refused",
  "user.change": "Account changed", "user.reset": "Account reset on the server", "session.end": "Session ended",
  "password.change": "Password changed", "settings.change": "Setting changed",
};

export function AuditPage() {
  const { data, error } = useLoad<{ entries: Entry[]; next: number | null }>("/audit");
  const [more, setMore] = useState<Entry[]>([]);
  const [next, setNext] = useState<number | null>();
  const [bad, setBad] = useState("");
  const cursor = next === undefined ? data?.next : next;
  const load = async () => {
    try {
      const page = await api<{ entries: Entry[]; next: number | null }>("GET", `/audit?before=${cursor}`);
      setMore([...more, ...page.entries]); setNext(page.next);
    } catch (e) { setBad(message(e)); }
  };
  return (
    <>
      <h1>Audit log</h1>
      <Notice>{error || bad}</Notice>
      <ul className="log">
        {[...(data?.entries ?? []), ...more].map((e) => (
          <li key={e.id} className={e.result === "refused" ? "refused" : ""}>
            <time dateTime={e.at}>{when(e.at)}</time>
            <span><strong>{ACTIONS[e.action] ?? e.action}</strong>{e.result === "refused" && " refused"}{e.target && `: ${e.target}`}</span>
            <small>{e.actor} from {e.ip}</small>
          </li>
        ))}
      </ul>
      {!!cursor && <button onClick={load}>Show older entries</button>}
    </>
  );
}

function browserName(ua: string): string {
  const os = /iPhone|iPad/.test(ua) ? "iPhone or iPad" : /Android/.test(ua) ? "Android" : /Windows/.test(ua) ? "Windows"
    : /Mac OS/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "Unknown device";
  const app = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
  return app ? `${app} on ${os}` : os;
}

export function AccountPage({ me, theme }: { me: Me; theme: ReactNode }) {
  const { data, error, reload } = useLoad<Device[]>("/auth/sessions");
  const [current, setCurrent] = useState("");
  const [fresh, setFresh] = useState("");
  const [bad, setBad] = useState("");
  const [done, setDone] = useState("");
  const end = async (id: number) => {
    try { await api("DELETE", `/auth/sessions/${id}`); setBad(""); } catch (e) { setBad(message(e)); }
    await reload();
  };
  return (
    <>
      <h1>Your account</h1>
      <p>{me.username}, {me.role}: {ROLE_HELP[me.role]}</p>
      {theme}
      <h2>Where you are logged in</h2>
      <Notice>{error || bad}</Notice>
      <ul className="list">
        {data?.map((d) => (
          <li key={d.id}>
            <div className="grow"><strong>{browserName(d.user_agent)}</strong><small>{d.ip}, last used {when(d.last_seen_at)}</small></div>
            {d.current ? <span>This device</span> : <button onClick={() => end(d.id)}>Log out</button>}
          </li>
        ))}
      </ul>
      <h2>Change password</h2>
      <Form submit="Change password" action={async () => {
        setDone("");
        await api("POST", "/auth/password", { current, new: fresh });
        setCurrent(""); setFresh(""); setDone("Password changed. Your other devices are logged out."); await reload();
      }}>
        <Field label="Current password" type="password" autoComplete="current-password" required value={current}
          onChange={(e) => setCurrent(e.target.value)} />
        <Field label="New password" hint="At least 12 characters" type="password" autoComplete="new-password" minLength={12}
          required value={fresh} onChange={(e) => setFresh(e.target.value)} />
        <Notice kind="good">{done}</Notice>
      </Form>
    </>
  );
}
