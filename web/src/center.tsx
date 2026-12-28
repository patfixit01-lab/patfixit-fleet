/** The command center: one tab for each kind of work. A question and the running action stay above all tabs. */
import { useCallback, useEffect, useState } from "react";
import { type Action, api, type AppList, type Host, type Me, type Operation, type Running } from "./api";
import { Live, Question, Status } from "./control";
import { AppPage, FixPage } from "./details";
import { DiscoveryPanel } from "./discovery";
import { useFreshCode } from "./fresh";
import { type Ask, CommandLine, Everything } from "./running";
import { Details, State } from "./servers";
import { ManyServers, NAMES } from "./several";
import { Form, message, Notice, useLoad } from "./ui";

const TABS = { apps: "Apps", install: "Install apps", manage: "Manage servers", line: "Command line", many: "Many servers", found: "Discovery" };
type Tab = keyof typeof TABS;
const usable = (h: Host) => h.control && h.status === "active" && h.online;

function whyNot(h: Host): string {
  if (h.status === "waiting") return "waits for approval";
  if (h.status === "blocked") return "is blocked, because its SSH host key changed";
  if (!h.online) return `doesn't answer. ${h.error}`.trim();
  return 'was joined as "Look only". Connect it again with "Look and control"';
}

export function CommandCenter({ me, detail }: { me: Me; detail: string }) {
  const [first, second, third = ""] = detail.split("/");
  const name = decodeURIComponent(third), inside = first === "app" || first === "fix";
  const tab: Tab = NAMES.includes(detail) ? "many" : first && first in TABS ? (first as Tab) : "apps";
  const { data: hosts, error } = useLoad<Host[]>("/hosts", 10);
  const { data: actions } = useLoad<Action[]>("/actions");
  const running = useLoad<Running[]>("/running", 10);
  const [asked, setAsked] = useState<{ host: Pick<Host, "id" | "name" | "address">; action: Action; target: string }>();
  const [shown, setShown] = useState<string>();
  const can = useCallback((name: string) => actions?.find((a) => a.action === name), [actions]);
  const ask: Ask = useCallback((host, name, target) => {
    const action = can(name);
    if (action) setAsked({ host, action, target });
  }, [can]);
  const started = useCallback((id: string) => { setAsked(undefined); setShown(id); }, []);
  const reload = running.reload;
  // The server reads its containers again right after an action. That takes a moment.
  const [round, setRound] = useState(0);
  const ended = useCallback(() => { setRound((n) => n + 1); setTimeout(() => void reload(true), 3000); }, [reload]);
  const ready = hosts?.filter(usable) ?? [];
  const others = hosts?.filter((h) => !usable(h)) ?? [];
  const tabs = (Object.keys(TABS) as Tab[]).filter((t) => t !== "install" || !actions || can("app.deploy"));
  const none = <p>No server is online that Fleet may control. Connect one under <a href="#servers">Servers</a> with "Look and control".</p>;
  return (
    <>
      <h1>Command center</h1>
      <nav className="tabs" aria-label="Command center">{tabs.map((t) =>
        <a key={t} href={`#command/${t}`} aria-current={t === tab && !inside ? "page" : undefined}>{TABS[t]}</a>)}</nav>
      <Notice>{error || running.error}</Notice>
      {others.length > 0 && tab !== "manage" && !inside && (
        <details className="notice warn"><summary>{others.length} of {hosts!.length} {hosts!.length === 1 ? "server" : "servers"} can't be controlled now</summary>
          <ul>{others.map((h) => <li key={h.id}><a href={h.status === "waiting" ? "#servers" : `#servers/${h.id}`}>{h.name}</a> {whyNot(h)}</li>)}</ul>
        </details>
      )}
      {asked && <Question {...asked} close={() => setAsked(undefined)} started={started} />}
      {shown && tab !== "manage" && <Live key={shown} id={shown} jump close={() => setShown(undefined)} ended={ended} />}
      {first === "app" && running.data && <AppPage key={detail} hostId={Number(second)} name={name} row={running.data.find((r) => r.host_id === Number(second) && r.name === name)} can={can} ask={ask} done={round} />}
      {first === "fix" && actions && <FixPage key={detail} hostId={Number(second)} problemKey={name} can={can} />}
      {tab === "apps" && !inside && running.data && (running.data.length || hosts?.length
        ? <Everything rows={running.data} several={(hosts?.length ?? 0) > 1} can={can} ask={ask} /> : none)}
      {tab === "install" && hosts && <Install hosts={ready.filter((h) => h.platform !== "windows")} none={none} />}
      {tab === "manage" && hosts && <Manage hosts={hosts} chosen={Number(second)} me={me} />}
      {tab === "line" && hosts && (ready.length ? <CommandLine hosts={ready} ask={ask} /> : none)}
      {tab === "many" && <ManyServers key={detail} start={NAMES.includes(detail) ? detail : ""} />}
      {tab === "found" && <DiscoveryPanel />}
    </>
  );
}

/** Remote management of one server: everything that its own page can do. */
function Manage({ hosts, chosen, me }: { hosts: Host[]; chosen: number; me: Me }) {
  const some = hosts.filter((h) => h.status !== "waiting");
  const now = some.find((h) => h.id === chosen) ?? some.find(usable) ?? some[0];
  if (!now) return <p>No server is connected yet. Connect one under <a href="#servers">Servers</a>.</p>;
  return (
    <>
      <nav className="pick" aria-label="Server">{some.map((h) => (
        <a key={h.id} href={`#command/manage/${h.id}`} aria-current={h.id === now.id ? "page" : undefined}><strong>{h.name}</strong><State host={h} /></a>
      ))}</nav>
      <Details key={now.id} id={now.id} admin={me.role === "admin"} operator={me.role !== "viewer"} embedded />
    </>
  );
}

function Install({ hosts, none }: { hosts: Host[]; none: React.ReactNode }) {
  const [id, setId] = useState<number>();
  const host = hosts.find((h) => h.id === id) ?? hosts[0];
  if (!host) return none;
  return (
    <>
      {hosts.length > 1 && <label className="field short"><span>Install on</span>
        <select value={host.id} onChange={(e) => setId(Number(e.target.value))}>{hosts.map((h) => <option key={h.id} value={h.id}>{h.name}</option>)}</select></label>}
      <Catalog key={host.id} host={host} />
    </>
  );
}

function Catalog({ host }: { host: Host }) {
  const { data, error, reload } = useLoad<AppList>(`/hosts/${host.id}/apps`);
  const open = useLoad<Operation[]>(`/operations?host_id=${host.id}`, 4);
  const [picked, setPicked] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [batch, setBatch] = useState("");
  const { field, guard } = useFreshCode();
  // Someone who leaves the page and comes back sees the installation that still runs.
  const going = open.data?.find((o) => o.action === "app.deploy" && o.batch && (o.status === "queued" || o.status === "running"))?.batch ?? "";
  useEffect(() => { if (going) setBatch((b) => b || going); }, [going]);
  const done = useCallback(() => void reload(true), [reload]);
  const found = data?.apps.filter((a) => `${a.name} ${a.description} ${a.category}`.toLowerCase().includes(search.toLowerCase())) ?? [];
  const groups = [...new Set(found.map((a) => a.category))];
  const go = () => guard(async () => {
    const ops = await api<Operation[]>("POST", `/hosts/${host.id}/install`, { apps: picked });
    setBatch(ops[0]!.batch); setPicked([]);
  });
  if (batch) return <Progress batch={batch} done={done} back={() => setBatch("")} />;
  return (
    <>
      <Notice>{error}</Notice>
      {!data && !error && <p className="dim">Asking PatFixIt on {host.name}</p>}
      {data && (
        <Form action={go} submit={picked.length ? `Install ${picked.length} ${picked.length === 1 ? "app" : "apps"} on ${host.name}` : "Choose apps first"} disabled={!picked.length}>
          <input type="search" aria-label="Search the catalog" placeholder={`Search ${data.apps.length} apps`} value={search} onChange={(e) => setSearch(e.target.value)} />
          {groups.map((g) => (
            <section key={g} aria-label={g}><h2>{g}</h2>
              <ul className="catalog">{found.filter((a) => a.category === g).map((a) => (
                <li key={a.name}><label className={a.deployed ? "in" : ""}>
                  <input type="checkbox" disabled={a.deployed} checked={a.deployed || picked.includes(a.name)}
                    onChange={(e) => setPicked((p) => (e.target.checked ? [...p, a.name] : p.filter((x) => x !== a.name)))} />
                  <span><strong>{a.name}</strong><small>{a.description}</small>{a.deployed && <small><span className="state good">Installed</span> <a href={`#command/app/${host.id}/patfixit_${a.name}`}>Details</a></small>}</span></label></li>
              ))}</ul></section>
          ))}
          <div className="bottom">{field}</div>
        </Form>
      )}
    </>
  );
}

function Progress({ batch, done, back }: { batch: string; done: () => void; back: () => void }) {
  const { data, error, reload } = useLoad<Operation[]>(`/operations?batch=${batch}`, 2);
  const [bad, setBad] = useState("");
  const ops = [...(data ?? [])].reverse();
  const now = ops.find((o) => o.status === "running") ?? ops.find((o) => o.status === "queued");
  const over = data !== undefined && !now;
  useEffect(() => { if (over) done(); }, [over, done]);
  const cancel = async (id: string) => { try { await api("DELETE", `/operations/${id}`); setBad(""); } catch (e) { setBad(message(e)); } await reload(true); };
  return (
    <>
      <h2>{over ? `${ops.filter((o) => o.status === "succeeded").length} of ${ops.length} installed` : "Installing"}</h2>
      <Notice>{error || bad}</Notice>
      {!over && <p>One after the other. You can leave this page, it goes on.</p>}
      <ul className="list">{ops.map((o) => (
        <li key={o.id}><div className="grow"><strong>{o.target}</strong><small>{o.note !== "Done" && o.note}</small></div>
          {o.status === "queued" && o.id !== now?.id ? <span className="state">Waits</span> : <Status op={o} />}
          {o.status === "queued" && o.id !== now?.id && <button aria-label={`Don't install ${o.target}`} onClick={() => cancel(o.id)}>Cancel</button>}
          {o.status !== "queued" && <a className="button" href={`#activity/${o.id}`}>Output</a>}</li>
      ))}</ul>
      {now && <Live key={now.id} id={now.id} />}
      {over && <div className="control"><a className="button primary" href="#command/apps">Open the apps</a><button onClick={back}>Install more</button></div>}
    </>
  );
}
