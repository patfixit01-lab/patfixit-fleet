/** Everything that changes a server: buttons, the question before, live output, apps, logs and the activity list. */
import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { type Action, api, ApiError, type AppList, type Container, type HostDetails, type Operation, type Said as Answer, type Unit } from "./api";
import { Changes } from "./discovery";
import { useFreshCode } from "./fresh";
import { Output } from "./output";
import { message, Notice, useLoad, when } from "./ui";

type Place = Pick<HostDetails, "id" | "name"> & { address?: string };
interface Control { newest: boolean; can: (action: string) => Action | undefined; ask: (action: string, target?: string) => void; busy: boolean }
const Context = createContext<Control>({ newest: false, can: () => undefined, ask: () => undefined, busy: false });

/** All actions for a whole server. A new one has to be put in a group here, or nobody sees it. */
export const GROUPS: [string, string[]][] = [
  ["Look", ["host.diagnose", "apps.check", "system.check"]],
  ["Apps", ["apps.update", "apps.backup", "apps.verify"]],
  ["System", ["system.update", "host.cleanup"]],
  ["Power", ["host.reboot", "host.poweroff"]],
];

/** Installed, but its port is open on the server itself only. */
export const closed = (ports: string) => /127\.0\.0\.1:\d+->/.test(ports) && !/(0\.0\.0\.0|\[::\]):\d+->\d+\/tcp/.test(ports.split(", ").filter((p) => !/:(80|443)->/.test(p)).join(", "));

export function ControlArea({ host, children }: { host: HostDetails; children: ReactNode }) {
  const { data: actions } = useLoad<Action[]>("/actions");
  const recent = useLoad<Operation[]>(`/operations?host_id=${host.id}`, 3);
  const [asked, setAsked] = useState<{ action: Action; target: string }>();
  const [shown, setShown] = useState<string>();
  const [mine, setMine] = useState<string>();  // started here: scroll to its result
  const [going, setGoing] = useState(false);  // started here and not ended yet. The list below knows that only later
  const usable = host.control && host.status === "active";
  // The list begins with the newest. What runs comes before what waits.
  const running = recent.data?.find((o) => o.status === "running") ?? recent.data?.findLast((o) => o.status === "queued");
  const busy = going || !!running;
  // An action that someone else started shows up here as well.
  useEffect(() => { if (running) setShown((s) => s ?? running.id); }, [running]);
  const agent = host.agent ?? 1;
  const suits = (a: Action) => host.platform !== "windows" || a.windows;
  const fits = (a: Action) => suits(a) && a.since <= agent;
  const can = (name: string) => (usable ? actions?.find((a) => a.action === name && fits(a)) : undefined);
  const general = usable ? actions?.filter((a) => !a.target && fits(a)) ?? [] : [];
  const reload = recent.reload;
  const ended = useCallback(async () => { await reload(); setGoing(false); }, [reload]);
  const started = useCallback((id: string) => { setAsked(undefined); setGoing(true); setMine(id); setShown(id); void reload(); }, [reload]);
  return (
    <Context.Provider value={{ newest: (host.agent ?? 1) >= 2, can, busy, ask: (name, target = "") => {
      const action = can(name);
      if (action) setAsked({ action, target });
    } }}>
      {general.length > 0 && (
        <div className="groups" aria-label="Control">
          {GROUPS.map(([title, names]) => {
            const some = names.map((n) => general.find((a) => a.action === n)).filter((a): a is Action => !!a);
            return some.length > 0 && (
              <section key={title} className="control" aria-label={title}><h3>{title}</h3>
                {some.map((a) => <button key={a.action} title={a.effect} className={a.action === "host.poweroff" ? "danger" : ""} disabled={busy && title === "Power"}
                  onClick={() => setAsked({ action: a, target: "" })}>{a.label}</button>)}
              </section>
            );
          })}
        </div>
      )}
      {!host.control && host.status === "active" && (
        <Notice kind="warn">Fleet can only look at this server. To control it, use "Add server" again and choose "Look and control".</Notice>
      )}
      {asked && <Question host={host} {...asked} close={() => setAsked(undefined)} started={started} />}
      {shown && <Live key={shown} id={shown} jump={shown === mine} close={() => setShown(undefined)} ended={ended} />}
      {children}
    </Context.Provider>
  );
}

export function Question({ host, action, target, close, started }:
  { host: Place; action: Action; target: string; close: () => void; started: (id: string) => void }) {
  const box = useRef<HTMLDialogElement>(null);
  const { field, guard } = useFreshCode();
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!box.current?.open) box.current?.showModal(); }, []);
  const go = async () => {
    if (busy) return;
    setBusy(true); setBad("");
    try {
      await guard(async () => started((await api<Operation>("POST", `/hosts/${host.id}/operations`, { action: action.action, target })).id));
    } catch (e) { setBad(message(e)); }
    setBusy(false);
  };
  return (
    <dialog ref={box} onClose={close} aria-labelledby="question">
      <form method="dialog" onSubmit={(e) => { e.preventDefault(); void go(); }}>
        <h2 id="question">{action.label}{target && `: ${target}`}</h2>
        <p>On <strong>{host.name}</strong>{host.address && ` (${host.address})`}. {action.effect}</p>
        {field}
        <Notice>{bad}</Notice>
        <div className="row">
          <button type="button" onClick={() => box.current?.close()}>Cancel</button>
          <button className="primary" disabled={busy}>{busy ? "Please wait" : action.label}</button>
        </div>
      </form>
    </dialog>
  );
}

const TONE: Record<Operation["status"], [string, string]> = {
  queued: ["warn", "Starting"], running: ["warn", "Running"], succeeded: ["good", "Done"], failed: ["bad", "Failed"], unknown: ["bad", "Not known"],
};
const isOpen = (o: Operation) => o.status === "queued" || o.status === "running";

export function Status({ op }: { op: Operation }) {
  const waits = op.status === "queued" && !!op.note;
  return <span className={`state ${TONE[op.status][0]}`}>{waits ? "Waits" : TONE[op.status][1]}</span>;
}

/** Link to what is new in an app. Read it before an update. */
export function Notes({ link, name }: { link: string; name: string }) {
  return link ? <a href={link} target="_blank" rel="noreferrer" aria-label={`What's new in ${name}`}>What's new</a> : null;
}

/** The same action once more, with the same question and the same checks as the first time. */
function Again({ op, started }: { op: Operation; started: (id: string) => void }) {
  const { data } = useLoad<Action[]>("/actions");
  const [asked, setAsked] = useState(false);
  const action = data?.find((a) => a.action === op.action);
  if (!action) return null;
  return (
    <>
      <button onClick={() => setAsked(true)}>Try again</button>
      {asked && <Question host={{ id: op.host_id, name: op.host }} action={action} target={op.target} close={() => setAsked(false)} started={(id) => { setAsked(false); started(id); }} />}
    </>
  );
}

function took(op: Operation): string {
  if (!op.finished_at) return "";
  const s = Math.max(0, (Date.parse(op.finished_at) - Date.parse(op.created_at)) / 1000);
  return s < 10 ? `${s.toFixed(1)} s` : s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`;
}

/** One action, with output that grows while it runs. */
export function Live({ id: first, close, ended, jump = false }: { id: string; jump?: boolean; close?: () => void; ended?: (op: Operation) => void }) {
  const [id, setId] = useState(first);  // "Try again" shows the new one here
  const [op, setOp] = useState<Operation>();
  const [bad, setBad] = useState("");
  const top = useRef<HTMLElement>(null);
  useEffect(() => { if (jump) top.current?.scrollIntoView({ block: "center" }); }, [jump]);
  useEffect(() => {
    let on = true, timer: ReturnType<typeof setTimeout>, pause = 150;
    const load = async () => {
      let again = true;
      try {
        const next = await api<Operation>("GET", `/operations/${id}`, undefined, true);
        if (!on) return;
        setOp(next); setBad(""); again = isOpen(next);
        if (!again) ended?.(next);
      } catch (e) { if (on) setBad(message(e)); again = !(e instanceof ApiError && [401, 404].includes(e.status)); }
      if (on && again) timer = setTimeout(load, pause = Math.min(1000, pause * 1.4));
    };
    void load();
    return () => { on = false; clearTimeout(timer); };
  }, [id, ended]);
  const cancel = async () => { try { await api("DELETE", `/operations/${id}`); setBad(""); } catch (e) { setBad(message(e)); } };
  // Docker only repeats the name of the container. That says nothing.
  const output = op?.output?.trim() === op?.target ? "" : op?.output ?? "";
  return (
    <section className="live" ref={top}>
      <Notice>{bad}</Notice>
      {op && (
        <>
          <div className="row" role="status"><strong>{op.label}{op.target && `: ${op.target}`}</strong><Status op={op} /><small>{took(op)}</small>
            {op.status === "queued" && op.note && <button onClick={cancel}>Cancel</button>}
            {op.status === "failed" && <Again op={op} started={setId} />}
            {close && !isOpen(op) && <button onClick={close}>Close</button>}</div>
          {op.note && op.note !== "Done" && <p>{op.note}</p>}
          {output ? <Output text={output} running={isOpen(op)} />
            : isOpen(op) && !(op.status === "queued" && op.note) && <p className="dim">Waiting for the first message. You can leave this page, it goes on.</p>}
        </>
      )}
    </section>
  );
}

export function ContainerButtons({ c, hostId }: { c: Container; hostId: number }) {
  const { can, ask, newest } = useContext(Context);
  const [open, setOpen] = useState<"" | "logs" | "inspect">("");
  const logs = open === "logs";
  if (!can("container.start") || c.project === "patfixit-fleet") return null;
  const names = c.state === "running" || c.state === "restarting" ? ["container.restart", "container.stop"] : ["container.start"];
  return (
    <>
      <div className="buttons">
        {names.map((n) => can(n) && <button key={n} aria-label={`${can(n)!.label} ${c.name}`} onClick={() => ask(n, c.name)}>{can(n)!.label}</button>)}
        <button aria-expanded={logs} aria-label={`Logs of ${c.name}`} onClick={() => setOpen(logs ? "" : "logs")}>{logs ? "Hide logs" : "Logs"}</button>
        {newest && <button aria-expanded={open === "inspect"} aria-label={`Details of ${c.name}`} onClick={() => setOpen(open === "inspect" ? "" : "inspect")}>
          {open === "inspect" ? "Hide details" : "Details"}</button>}
      </div>
      {logs && (newest ? <Said hostId={hostId} line={(n) => `docker logs --tail ${n} ${c.name}`} long />
        : <Logs path={`/hosts/${hostId}/containers/${encodeURIComponent(c.name)}/logs`} />)}
      {open === "inspect" && <Said hostId={hostId} line={() => `docker inspect ${c.name}`} />}
    </>
  );
}

function Logs({ path }: { path: string }) {
  const { data, error, reload } = useLoad<{ text: string }>(path);
  const box = useRef<HTMLPreElement>(null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [data]);
  return (
    <div className="logs">
      <Notice>{error}</Notice>
      {data ? <pre ref={box} tabIndex={0}>{data.text || "No messages."}</pre> : !error && <p className="dim">Loading</p>}
      <button onClick={() => reload()}>Load again</button>
    </div>
  );
}

/** The answer to one command that only looks. long: with a choice of how many lines. */
export function Said({ hostId, line, long = false }: { hostId: number; line: (lines: number) => string; long?: boolean }) {
  const [lines, setLines] = useState(200);
  const [text, setText] = useState<string>();
  const [bad, setBad] = useState("");
  const box = useRef<HTMLPreElement>(null);
  const command = line(lines);
  const last = useRef(0);
  const load = useCallback(async () => {
    const mine = ++last.current;
    try {
      const r = await api<Answer>("POST", `/hosts/${hostId}/console`, { line: command });
      if (mine === last.current) { setText(r.kind === "output" ? r.text : ""); setBad(""); }
    } catch (e) { if (mine === last.current) setBad(message(e)); }
  }, [hostId, command]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (box.current && long) box.current.scrollTop = box.current.scrollHeight; }, [text, long]);
  return (
    <div className="logs">
      <Notice>{bad}</Notice>
      {text !== undefined ? <pre ref={box} tabIndex={0}>{text || "No messages."}</pre> : !bad && <p className="dim">Loading</p>}
      <div className="buttons">
        <button onClick={load}>Load again</button>
        {long && <select aria-label="Lines" value={lines} onChange={(e) => setLines(Number(e.target.value))}>
          {[50, 200, 500, 2000].map((n) => <option key={n} value={n}>Last {n} lines</option>)}</select>}
      </div>
    </div>
  );
}

export const serviceActions = (running: boolean, safe = true) =>
  running ? ["service.restart", ...(safe ? ["service.stop"] : [])] : ["service.start"];

function ServiceButtons({ name, running, safe, hostId }: { name: string; running: boolean; safe?: boolean; hostId: number }) {
  const { can, ask } = useContext(Context);
  const [logs, setLogs] = useState(false);
  if (!can("service.restart")) return null;
  return (
    <>
      <div className="buttons">
        {serviceActions(running, safe).map((n) => can(n) && <button key={n} aria-label={`${can(n)!.label} ${name}`} onClick={() => ask(n, name)}>
          {can(n)!.label.replace(" service", "")}</button>)}
        <button aria-expanded={logs} aria-label={`Logs of ${name}`} onClick={() => setLogs(!logs)}>{logs ? "Hide logs" : "Logs"}</button>
      </div>
      {logs && <Said hostId={hostId} line={(n) => `journalctl -u ${name} -n ${n}`} long />}
    </>
  );
}

/** Apps outside Docker are found by their open ports. The whole list of services is asked for only when someone wants it. */
export function Services({ host }: { host: HostDetails }) {
  const { can, newest } = useContext(Context);
  const [all, setAll] = useState(false);
  if (!newest) return null;
  return (
    <>
      <h2>Outside Docker</h2>
      {host.services.length ? (
        <ul className="containers">{host.services.map((s) => (
          <li key={s.name}><div className="grow"><strong>{s.name.replace(/\.service$/, "")}</strong><small>{s.description}</small></div>
            <span className="state good">Running</span><small className="numbers">Port {s.ports.join(", ")}</small>
            <ServiceButtons name={s.name} running hostId={host.id} /></li>
        ))}</ul>
      ) : <p>No other app listens on the network.</p>}
      {host.online && can("service.restart") && (all ? <AllServices host={host} /> : <button className="spaced" onClick={() => setAll(true)}>Show all services</button>)}
    </>
  );
}

function AllServices({ host }: { host: HostDetails }) {
  const { busy } = useContext(Context);
  const { data, error, reload } = useLoad<Unit[]>(`/hosts/${host.id}/services`);
  const [search, setSearch] = useState("");
  const before = useRef(busy);
  useEffect(() => { if (before.current && !busy) void reload(true); before.current = busy; }, [busy, reload]);
  return (
    <>
      <h2>All services</h2>
      <Notice>{error}</Notice>
      {!data && !error && <p className="dim">Loading</p>}
      {data && <input type="search" aria-label="Search services" placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} />}
      <ul className="containers">{data?.filter((u) => `${u.name} ${u.description}`.toLowerCase().includes(search.toLowerCase())).map((u) => (
        <li key={u.name}><div className="grow"><strong>{u.name.replace(/\.service$/, "")}</strong><small>{u.description}</small></div>
          <span className={`state ${u.active === "active" ? "good" : u.active === "failed" ? "bad" : ""}`}>{u.sub}</span><small className="numbers" />
          <ServiceButtons name={u.name} running={u.active === "active"} safe={u.safe} hostId={host.id} /></li>
      ))}</ul>
    </>
  );
}

export function Apps({ host }: { host: HostDetails }) {
  const { can, ask, busy } = useContext(Context);
  const allowed = !!can("app.update");
  return allowed ? <AppsList host={host} can={can} ask={ask} busy={busy} /> : null;
}

function AppsList({ host, can, ask, busy }: { host: HostDetails } & Omit<Control, "newest">) {
  const { data, error, reload } = useLoad<AppList>(`/hosts/${host.id}/apps`);
  const [search, setSearch] = useState("");
  const [all, setAll] = useState(false);
  const before = useRef(busy);
  useEffect(() => { if (before.current && !busy) void reload(true); before.current = busy; }, [busy, reload]);
  const match = (a: AppList["apps"][number]) => `${a.name} ${a.description}`.toLowerCase().includes(search.toLowerCase());
  const installed = data?.apps.filter((a) => a.deployed) ?? [];
  const others = data?.apps.filter((a) => !a.deployed && match(a)) ?? [];
  return (
    <>
      <h2>Apps</h2>
      <Notice>{error}</Notice>
      {!data && !error && <p className="dim">Asking PatFixIt on the server</p>}
      {data && !installed.length && <p>PatFixIt has not installed an app here yet.</p>}
      <ul className="list">
        {installed.map((a) => {
          const c = host.containers.find((x) => x.name === `patfixit_${a.name}`);
          const open = a.port && c?.state === "running" && c.ports.includes(`0.0.0.0:${a.port}->`);
          return (
            <li key={a.name}>
              <div className="grow"><strong>{a.name}</strong><small>{a.description}{c && `, ${c.health || c.state}`}</small>
                {c && closed(c.ports) && <small>{a.database ? "Only this server can reach it, for safety." : "Only this server can open it, until you open it to the network."}</small>}
                {a.hint && <small className="hint">{a.hint}</small>}{a.notes && <small><Notes link={a.notes} name={a.name} /></small>}</div>
              {open && <a className="button" href={`http://${host.address}:${a.port}`} target="_blank" rel="noreferrer">Open</a>}
              {[...(c && !a.database ? [closed(c.ports) ? "app.share" : ""] : []), "app.update", "app.remove"].map((n) => can(n) && <button key={n} aria-label={`${can(n)!.label} ${a.name}`}
                onClick={() => ask(n, a.name)}>{can(n)!.label}</button>)}
            </li>
          );
        })}
      </ul>
      {data && can("app.deploy") && (all ? (
        <>
          <h2>Install an app</h2>
          <input type="search" aria-label="Search apps" placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} />
          <ul className="list">{others.map((a) => (
            <li key={a.name}><div className="grow"><strong>{a.name}</strong><small>{a.description}</small></div>
              <button aria-label={`Install ${a.name}`} onClick={() => ask("app.deploy", a.name)}>Install</button></li>
          ))}</ul>
        </>
      ) : <button className="spaced" onClick={() => setAll(true)}>Install an app ({data.apps.length - installed.length} available)</button>)}
      {data && <p className="dim">{data.engine}</p>}
    </>
  );
}

export function ActivityPage({ detail }: { detail: string }) {
  const { data, error } = useLoad<Operation[]>("/operations", 5);
  if (/^[0-9a-f]{32}$/.test(detail)) return <><a href="#activity">All activity</a><Live id={detail} /></>;
  return (
    <>
      <h1>Activity</h1>
      <Notice>{error}</Notice>
      {data?.length === 0 && <p>Nothing was done yet. Open a server to control it.</p>}
      <ul className="list">
        {data?.map((o) => (
          <li key={o.id}>
            <div className="grow"><a href={`#activity/${o.id}`}><strong>{o.label}{o.target && `: ${o.target}`}</strong></a>
              <small>{o.host}, {o.by}, {when(o.created_at)}{o.note && o.note !== "Done" && `. ${o.note}`}</small></div>
            <Status op={o} />
          </li>
        ))}
      </ul>
      <h2>Found by discovery</h2>
      <Changes />
    </>
  );
}
