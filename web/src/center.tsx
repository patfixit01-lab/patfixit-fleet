/** The command center: one tab for each kind of work. A question and the running action stay above all tabs. */
import { useCallback, useEffect, useRef, useState } from "react";
import { type Action, type Answered, api, type AppList, type Host, type HostDetails, type Me, type Operation, type Running } from "./api";
import { Live, Notes, Question, Status } from "./control";
import { AppPage, FixPage } from "./details";
import { DiscoveryPanel } from "./discovery";
import { useFreshCode } from "./fresh";
import { newer, until } from "./newer";
import { Phone } from "./phone";
import { type Ask, CommandLine, Everything } from "./running";
import { Details, State } from "./servers";
import { ManyServers, NAMES } from "./several";
import { Form, message, Notice, useLoad } from "./ui";

const TABS = { apps: "Apps", install: "Install apps", manage: "Manage servers", line: "Command line", many: "Many servers", found: "Discovery", phone: "Phone" };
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
  // Fleet reads the containers again right after an action. How long that takes depends on the server.
  const waiting = useRef(0);
  useEffect(() => () => { waiting.current++; }, []);
  const [round, setRound] = useState(0);
  const ended = useCallback(async (op: Operation) => {
    const mine = ++waiting.current, needed = () => mine === waiting.current;
    setRound((n) => n + 1);
    await until(async () => newer((await api<HostDetails>("GET", `/hosts/${op.host_id}`, undefined, true)).containers_at, op.finished_at), needed);
    if (needed()) void reload();
  }, [reload]);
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
      {tab === "phone" && hosts && running.data && (hosts.length ? <Phone hosts={hosts} rows={running.data} can={can} ask={ask} /> : none)}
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
  const [chosen, setChosen] = useState<number[]>();
  const on = hosts.filter((h) => (chosen ?? [hosts[0]!.id]).includes(h.id));  // a server that comes back later is never chosen by itself
  if (!hosts.length) return none;
  return (
    <>
      {hosts.length > 1 && (
        <fieldset className="chips"><legend>Install on</legend>
          {hosts.map((h) => <label key={h.id}><input type="checkbox" checked={on.includes(h)}
            onChange={(e) => setChosen(e.target.checked ? [...on.map((x) => x.id), h.id] : on.map((x) => x.id).filter((x) => x !== h.id))} />{h.name}</label>)}
          <button type="button" className="link" onClick={() => setChosen(on.length === hosts.length ? [] : hosts.map((h) => h.id))}>{on.length === hosts.length ? "None" : "All"}</button>
        </fieldset>
      )}
      {on.length ? <Catalog key={on.map((h) => h.id).join()} hosts={on} /> : <p>Choose a server first.</p>}
    </>
  );
}

type Offer = AppList["apps"][number] & { on: number[]; missing: number[] };  // the servers that have it, and those that don't

/** The catalogs of all chosen servers as one. A server that doesn't answer is left out, and says so. */
function useCatalogs(hosts: Host[]) {
  const [apps, setApps] = useState<Offer[]>();
  const [bad, setBad] = useState<string[]>([]);
  const [round, setRound] = useState(0);
  useEffect(() => {
    let here = true;
    void Promise.all(hosts.map(async (h) => {
      try { return { h, list: (await api<AppList>("GET", `/hosts/${h.id}/apps`)).apps, error: "" }; }
      catch (e) { return { h, list: [] as AppList["apps"], error: `${h.name}: ${message(e)}` }; }
    })).then((all) => {
      if (!here) return;
      const found = new Map<string, Offer>();
      for (const { h, list } of all) for (const a of list) {
        const one = found.get(a.name) ?? { ...a, on: [], missing: [] };
        (a.deployed ? one.on : one.missing).push(h.id);
        found.set(a.name, one);
      }
      setApps([...found.values()]); setBad(all.map((x) => x.error).filter(Boolean));
    });
    return () => { here = false; };
    // The parent gives this component a new key when other servers are chosen.
  }, [round]);
  return { apps, bad, reload: useCallback(() => setRound((n) => n + 1), []) };
}

function Catalog({ hosts }: { hosts: Host[] }) {
  const { apps, bad, reload } = useCatalogs(hosts);
  const open = useLoad<Operation[]>("/operations", 4);
  const [picked, setPicked] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [batch, setBatch] = useState("");
  const [refused, setRefused] = useState<string[]>([]);
  const { field, guard } = useFreshCode();
  // Someone who leaves the page and comes back sees the installation that still runs.
  const going = open.data?.find((o) => o.action === "app.deploy" && o.batch && hosts.some((h) => h.id === o.host_id) && (o.status === "queued" || o.status === "running"))?.batch ?? "";
  useEffect(() => { if (going) setBatch((b) => b || going); }, [going]);
  const found = apps?.filter((a) => `${a.name} ${a.description} ${a.category}`.toLowerCase().includes(search.toLowerCase())) ?? [];
  const groups = [...new Set(found.map((a) => a.category))];
  const items = apps?.filter((a) => picked.includes(a.name)).flatMap((a) => a.missing.map((host_id) => ({ host_id, target: a.name }))) ?? [];
  const where = hosts.length === 1 ? hosts[0]!.name : `${new Set(items.map((i) => i.host_id)).size} servers`;
  const go = () => guard(async () => {
    const answers = await api<Answered[]>("POST", "/operations/list", { action: "app.deploy", items });
    setRefused(answers.flatMap((a) => ("error" in a ? [`${a.target} on ${hosts.find((h) => h.id === a.host_id)?.name}: ${a.error}`] : [])));
    setBatch(answers.map((a) => ("batch" in a ? a.batch : "")).find(Boolean) ?? ""); setPicked([]);
  });
  const notes = <Notice>{[...bad, ...refused].join(" ")}</Notice>;
  if (batch) return <>{notes}<Progress batch={batch} done={reload} back={() => { setBatch(""); setRefused([]); }} /></>;
  return (
    <>
      {notes}
      {!apps && <p className="dim">Asking PatFixIt on {hosts.map((h) => h.name).join(", ")}</p>}
      {apps && apps.length > 0 && (
        <Form action={go} submit={picked.length ? `Install ${picked.length} ${picked.length === 1 ? "app" : "apps"} on ${where}` : "Choose apps first"} disabled={!items.length || items.length > 200}>
          <input type="search" aria-label="Search the catalog" placeholder={`Search ${apps.length} apps`} value={search} onChange={(e) => setSearch(e.target.value)} />
          {groups.map((g) => (
            <section key={g} aria-label={g}><h2>{g}</h2>
              <ul className="catalog">{found.filter((a) => a.category === g).map((a) => {
                const all = a.missing.length === 0;
                return (
                  <li key={a.name}><label className={all ? "in" : ""}>
                    <input type="checkbox" disabled={all} checked={all || picked.includes(a.name)}
                      onChange={(e) => setPicked((p) => (e.target.checked ? [...p, a.name] : p.filter((x) => x !== a.name)))} />
                    <span><strong>{a.name}</strong><small>{a.description}</small>
                      {a.on.length > 0 && <small><span className="state good">{all ? "Installed" : `On ${a.on.map((id) => hosts.find((h) => h.id === id)?.name).join(", ")}`}</span>{" "}
                        {hosts.length === 1 && <a href={`#command/app/${hosts[0]!.id}/patfixit_${a.name}`}>Details</a>}</small>}
                      {a.notes && <small><Notes link={a.notes} name={a.name} /></small>}</span></label></li>
                );
              })}</ul></section>
          ))}
          {items.length > 200 && <Notice>At most 200 installations at once. Choose fewer apps or servers.</Notice>}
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
  const now = ops.filter((o) => o.status === "running");  // one on each server
  const over = data !== undefined && !ops.some((o) => o.status === "running" || o.status === "queued");
  const several = new Set(ops.map((o) => o.host_id)).size > 1;
  useEffect(() => { if (over) done(); }, [over, done]);
  const cancel = async (id: string) => { try { await api("DELETE", `/operations/${id}`); setBad(""); } catch (e) { setBad(message(e)); } await reload(true); };
  return (
    <>
      <h2>{over ? `${ops.filter((o) => o.status === "succeeded").length} of ${ops.length} installed` : "Installing"}</h2>
      <Notice>{error || bad}</Notice>
      {!over && <p>One after the other{several && " on each server"}. You can leave this page, it goes on.</p>}
      <ul className="list">{ops.map((o) => (
        <li key={o.id}><div className="grow"><strong>{o.target}{several && ` on ${o.host}`}</strong><small>{o.note !== "Done" && o.note}</small></div>
          <Status op={o} />
          {o.status === "queued" && <button aria-label={`Don't install ${o.target}${several ? ` on ${o.host}` : ""}`} onClick={() => cancel(o.id)}>Cancel</button>}
          {o.status !== "queued" && <a className="button" href={`#activity/${o.id}`}>Output</a>}</li>
      ))}</ul>
      {now.map((o) => <Live key={o.id} id={o.id} />)}
      {over && <div className="control"><a className="button primary" href="#command/apps">Open the apps</a><button onClick={back}>Install more</button></div>}
    </>
  );
}
