import { type ReactNode, useState } from "react";
import { api, type Customer, type Device, type Entry, type Host, type Me, type Overview, type Role, type User } from "./api";
import { adminApi } from "./fresh";
import { Alerts } from "./alerts";
import { Customers, Sees, type Seen } from "./customers";
import { FixLink } from "./details";
import { HostGrid } from "./servers";
import { QuickActions } from "./several";
import { TermixAddress } from "./ssh";
import { Tokens } from "./tokens";
import { ago, Field, Form, message, Notice, useLoad, when } from "./ui";

const ROLE_HELP: Record<Role, string> = { viewer: "can look", operator: "can also run everyday actions", admin: "can do everything" };

function Tile({ label, value, note, tone = "" }: { label: string; value: string | null; note: string; tone?: string }) {
  return (
    <div className="tile">
      <span>{label}</span>
      <strong className={value === null ? "unknown" : tone}>{value ?? "Not known"}</strong>
      <small>{note}</small>
    </div>
  );
}

export function OverviewPage({ me }: { me: Me }) {
  const { data, error } = useLoad<Overview>("/overview", 5);
  const hosts = useLoad<Host[]>("/hosts", 5);
  const s = data?.servers;
  const connected = hosts.data?.filter((h) => h.status !== "waiting") ?? [];
  const troubled = connected.filter((h) => h.problems.length > 0);
  return (
    <>
      <h1>Overview</h1>
      <Notice>{error || hosts.error}</Notice>
      {!!data?.accounts_waiting && <WaitingNote n={data.accounts_waiting} one="account is" many="accounts are" to="users" />}
      {!!s?.waiting && <WaitingNote n={s.waiting} one="server is" many="servers are" to="servers" />}
      {s && s.total > 0 && (
        <div className="tiles">
          <Tile label="Servers online" value={`${s.online} of ${s.total}`} note={s.online < s.total ? "Some don't answer" : "All answer"}
            tone={s.online < s.total ? "bad" : ""} />
          <Tile label="Containers running" value={s.containers_total === null ? null : `${s.containers_running} of ${s.containers_total}`}
            note="On servers that are online" />
          <Tile label="Problems" value={s.problems === null ? null : String(s.problems)} note={s.problems ? "Listed below" : "Nothing needs you"}
            tone={s.problems ? "bad" : ""} />
        </div>
      )}
      {data?.delivery?.map((x) => <Notice key={x.channel}>{`Alerts are not arriving: ${x.problem}, first ${ago(x.since)}. See Settings, Alerts.`}</Notice>)}
      {data?.certificate?.problem && <Notice>{data.certificate.problem}</Notice>}
      {data?.backup?.problem && <Notice>{`Fleet's own backup: ${data.backup.problem}`}</Notice>}
      {data?.backup && !data.backup.problem && <p><small>{!data.backup.on
        ? <>Fleet makes no backups by itself yet. On its server: <code>sudo ./install.sh schedule on</code></>
        : `Fleet's last backup: ${data.backup.good_at ? ago(data.backup.good_at) : ""}, tested, ${data.backup.copied ? "with a copy on another machine" : "on this server only"}`}</small></p>}
      <QuickActions hosts={connected} admin={me.role === "admin"} />
      {troubled.length > 0 && (
        <>
          <h2>Needs a look</h2>
          <ul className="log">
            {troubled.flatMap((h) => h.problems.map((p) => (
              <li key={`${h.id} ${p.text}`} className={`problem ${p.level}`}>
                <a href={`#servers/${h.id}`}>{h.name}</a><span>{p.text}</span>
                {p.action ? <FixLink hostId={h.id} problem={p} /> : <a className="button" href={`#servers/${h.id}`} aria-label={`Look at ${h.name}: ${p.text}`}>Open</a>}
              </li>
            )))}
          </ul>
        </>
      )}
      {connected.length > 0 && <><h2>Servers</h2><HostGrid hosts={connected} /></>}
      {s?.total === 0 && !s.waiting && (
        <section className="empty">
          <h2>No servers yet</h2>
          {me.role === "admin"
            ? <><p>Connect your first server. It takes one command there and one click here.</p>
                <a className="button primary" href="#servers/add">Add server</a></>
            : <p>{me.sees_nothing ? "An admin has to choose first which customers you may see." : "An admin has to connect a server first."}</p>}
        </section>
      )}
      {data && <p className="dim end">Fleet {data.version}</p>}
    </>
  );
}

function WaitingNote({ n, one, many, to }: { n: number; one: string; many: string; to: string }) {
  return (
    <div className="notice warn row">
      <span>{n} {n === 1 ? one : many} waiting for approval.</span>
      <a className="button" href={`#${to}`}>Review</a>
    </div>
  );
}

export function UsersPage() {
  const { data, error, reload } = useLoad<User[]>("/users");
  const settings = useLoad<{ signup: boolean }>("/settings");
  const customers = useLoad<Customer[]>("/customers");
  const [bad, setBad] = useState("");
  const [ask, setAsk] = useState<number>();
  const run = async (f: () => Promise<unknown>) => {
    setBad(""); setAsk(undefined);
    try { await f(); } catch (e) { setBad(message(e)); }
    await Promise.all([reload(), settings.reload(), customers.reload()]);
  };
  const change = (u: User, body: object) => run(() => adminApi("PATCH", `/users/${u.id}`, body));
  const waiting = data?.filter((u) => u.status === "pending") ?? [];
  const others = data?.filter((u) => u.status !== "pending") ?? [];
  return (
    <>
      <h1>Users</h1>
      <Notice>{error || bad}</Notice>
      {waiting.length > 0 && <h2>Waiting for approval</h2>}
      <ul className="list">{customers.data && waiting.map((u) => <Waiting key={u.id} user={u} customers={customers.data!}
        approve={(role, seen) => change(u, { role, status: "active", ...seen })} refuse={() => run(() => api("DELETE", `/users/${u.id}`))} />)}</ul>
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
                {u.role !== "admin" && customers.data && <Sees user={u.username} all={u.all_customers} chosen={u.customers} customers={customers.data}
                  save={(seen) => change(u, seen)} />}
              </>
            )}
          </li>
        ))}
      </ul>
      {customers.data && <Customers customers={customers.data} run={run} />}
      {settings.data && (
        <label className="check"><input type="checkbox" checked={settings.data.signup}
          onChange={(e) => run(() => adminApi("PATCH", "/settings", { signup: e.target.checked }))} />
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

function Waiting({ user, customers, approve, refuse }: { user: User; customers: Customer[]; approve: (r: Role, seen: Seen) => void; refuse: () => void }) {
  // Without any customers there is nothing to keep apart.
  const [seen, setSeen] = useState<Seen>({ all_customers: customers.length === 0, customers: [] });
  const [role, setRole] = useState<Role>("viewer");
  return (
    <li>
      <div className="grow"><strong>{user.username}</strong><small>Asked on {when(user.created_at)}</small></div>
      <RolePicker value={role} label={`Role for ${user.username}`} onChange={setRole} />
      <button className="primary" onClick={() => approve(role, seen)}>Approve</button>
      <button onClick={refuse}>Refuse</button>
      {role !== "admin" && <Sees user={user.username} all={seen.all_customers} chosen={seen.customers} customers={customers} save={setSeen} />}
    </li>
  );
}

const ACTIONS: Record<string, string> = {
  "login": "Login", "logout": "Logout", "setup": "First admin created", "setup.code": "Setup code made on the server",
  "totp.setup": "Authenticator set up", "account.request": "Asked for an account", "account.refuse": "Account refused",
  "user.change": "Account changed", "user.reset": "Account reset on the server", "session.end": "Session ended",
  "password.change": "Password changed", "settings.change": "Setting changed", "host.code": "Join code made", "host.code.cancel": "Join codes cancelled", "command.run": "Command", "customer.change": "Customer renamed", "customer.remove": "Customer removed", "discovery.change": "Changes found", "discovery.scan": "Scan started", "discovery.settings": "Discovery changed", "discovery.reviewed": "Changes reviewed",
  "integration.approve": "Check approved", "integration.remove": "Check removed", "integration.move": "Check follows a new port", "inventory.ignore": "Set aside", "inventory.offer": "Offered again",
  "host.join": "Server asked to join", "host.approve": "Server approved", "host.remove": "Server removed", "host.change": "Server renamed or moved", "alerts.change": "Alerts changed",
  "host.blocked": "Server blocked", "action.start": "Action started", "action.end": "Action ended", "logs.read": "Logs read",
  "code.fresh": "New code for an action", "token.create": "API token made", "token.delete": "API token deleted",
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
          <li key={e.id} className={e.result === "ok" ? "" : "refused"}>
            <time dateTime={e.at}>{when(e.at)}</time>
            <span><strong>{ACTIONS[e.action] ?? e.action}</strong>{e.result !== "ok" && ` ${e.result === "unknown" ? "without a known result" : e.result}`}{e.target && `: ${e.target}`}</span>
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
      <h1>Settings</h1>
      <h2>Your account</h2>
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
      {me.role === "admin" && <><TermixAddress /><Alerts /><Tokens /></>}
    </>
  );
}
