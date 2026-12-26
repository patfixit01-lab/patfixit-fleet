/** The command center: a command line, and everything that runs on all servers, on one page. */
import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type Action, api, type Host, type Running, type Said as Answer } from "./api";
import { Live, Question, Said, serviceActions } from "./control";
import { DiscoveryPanel } from "./discovery";
import { ContainerState, rank } from "./servers";
import { NAMES } from "./several";
import { message, Notice, size, useLoad } from "./ui";

type Asked = { host: Pick<Host, "id" | "name" | "address">; action: Action; target: string };
const usable = (h: Host) => h.control && h.status === "active" && h.online;

function whyNot(h: Host): string {
  if (h.status === "waiting") return "waits for approval";
  if (h.status === "blocked") return "is blocked, because its SSH host key changed";
  if (!h.online) return `doesn't answer. ${h.error}`.trim();
  return 'was joined as "Look only". Connect it again with "Look and control"';
}

export function CommandCenter() {
  const { data: hosts, error } = useLoad<Host[]>("/hosts", 10);
  const { data: actions } = useLoad<Action[]>("/actions");
  const running = useLoad<Running[]>("/running", 10);
  const [asked, setAsked] = useState<Asked>();
  const [shown, setShown] = useState<string>();
  const can = useCallback((name: string) => actions?.find((a) => a.action === name), [actions]);
  const ask = useCallback((host: Asked["host"], name: string, target: string) => {
    const action = can(name);
    if (action) setAsked({ host, action, target });
  }, [can]);
  const started = useCallback((id: string) => { setAsked(undefined); setShown(id); }, []);
  const reload = running.reload;
  // The server reads its containers again right after an action. That takes a moment.
  const ended = useCallback(() => { setTimeout(() => void reload(true), 3000); }, [reload]);
  const ready = hosts?.filter(usable) ?? [];
  const others = hosts?.filter((h) => !usable(h)) ?? [];
  const many = NAMES.map(can).filter((a): a is Action => !!a);
  return (
    <>
      <h1>Command center</h1>
      <Notice>{error || running.error}</Notice>
      {hosts?.length === 0 && <p>No server is connected yet. Connect one under <a href="#servers">Servers</a>.</p>}
      {others.length > 0 && (
        <div className="notice warn">
          {ready.length ? "Not all servers can be controlled now:" : "No server can be controlled now:"}
          <ul>{others.map((h) => <li key={h.id}><a href={h.status === "waiting" ? "#servers" : `#servers/${h.id}`}>{h.name}</a> {whyNot(h)}</li>)}</ul>
        </div>
      )}
      {ready.length > 0 && <CommandLine hosts={ready} ask={ask} />}
      {asked && <Question {...asked} close={() => setAsked(undefined)} started={started} />}
      {shown && <Live key={shown} id={shown} jump close={() => setShown(undefined)} ended={ended} />}
      <DiscoveryPanel />
      {ready.filter((h) => h.platform !== "windows").length > 1 && many.length > 0 && (
        <>
          <h2>On many servers</h2>
          <section className="control" aria-label="On many servers">{many.map((a) => <a key={a.action} className="button" href={`#command/${a.action}`}>{a.label}</a>)}</section>
        </>
      )}
      {running.data && <Everything rows={running.data} several={(hosts?.length ?? 0) > 1} can={can} ask={ask} />}
    </>
  );
}

interface Result { id: number; line: string; host: string; answer?: Answer; bad?: string }

function CommandLine({ hosts, ask }: { hosts: Host[]; ask: (host: Host, action: string, target: string) => void }) {
  const { data: help } = useLoad<{ command: string; what: string }[]>("/console");
  const [on, setOn] = useState<number[]>(hosts.slice(0, 1).map((h) => h.id));  // a server that comes back later is never chosen by itself
  const [line, setLine] = useState("");
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<Result[]>([]);
  const typed = useRef<string[]>([]);
  const at = useRef(0);
  const count = useRef(0);
  const input = useRef<HTMLInputElement>(null);
  const chosen = hosts.length === 1 ? hosts : hosts.filter((h) => on.includes(h.id));
  const run = async (e: FormEvent) => {
    e.preventDefault();
    const text = line.trim();
    if (busy || !text) return;
    if (!chosen.length) { setBad("Choose a server."); return; }
    setBusy(true); setBad("");
    typed.current = [...typed.current.filter((x) => x !== text), text].slice(-50);
    at.current = typed.current.length;
    const found = await Promise.all(chosen.map(async (h): Promise<Result> => {
      const base = { id: ++count.current, line: text, host: h.name };
      try { return { ...base, answer: await api<Answer>("POST", `/hosts/${h.id}/console`, { line: text }) }; }
      catch (x) { return { ...base, bad: message(x) }; }
    }));
    setBusy(false);
    const change = found.map((r) => r.answer).find((a) => a?.kind === "action");
    if (change?.kind === "action") {
      if (chosen.length > 1) setBad("This changes something. Choose one server for it.");
      else { ask(chosen[0]!, change.action, change.target); setLine(""); }
      return;
    }
    setLine("");
    setResults((old) => [...found, ...old].slice(0, 20));
  };
  const recall = (step: number) => {
    at.current = Math.min(typed.current.length, Math.max(0, at.current + step));
    setLine(typed.current[at.current] ?? "");
  };
  return (
    <section className="console" aria-label="Command line">
      <h2>Command line</h2>
      {hosts.length > 1 && (
        <div className="chips" role="group" aria-label="Servers">
          {hosts.map((h) => <label key={h.id}><input type="checkbox" checked={on.includes(h.id)}
            onChange={(e) => setOn((o) => (e.target.checked ? [...o, h.id] : o.filter((x) => x !== h.id)))} />{h.name}</label>)}
          <button type="button" className="link" onClick={() => setOn(chosen.length === hosts.length ? [] : hosts.map((h) => h.id))}>{chosen.length === hosts.length ? "None" : "All"}</button>
        </div>
      )}
      <form onSubmit={run}>
        <input ref={input} aria-label="Command" value={line} onChange={(e) => setLine(e.target.value)} placeholder={hosts.length === 1 ? `Command for ${hosts[0]!.name}, such as docker ps` : "docker ps"}
          autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} maxLength={300}
          onKeyDown={(e) => { if (e.key === "ArrowUp") { e.preventDefault(); recall(-1); } else if (e.key === "ArrowDown") { e.preventDefault(); recall(1); } }} />
        <button className="primary" disabled={busy}>{busy ? "Running" : "Run"}</button>
      </form>
      <Notice>{bad}</Notice>
      <details>
        <summary>What it knows</summary>
        <p className="dim">This isn't a full shell. Commands that change something ask first.</p>
        <ul className="known">{help?.map((x) => <li key={x.command}><button type="button" className="link" onClick={() => { setLine(x.command); input.current?.focus(); }}>{x.command}</button><small>{x.what}</small></li>)}</ul>
      </details>
      {results.length > 0 && (
        <>
          {results.map((r) => (
            <article key={r.id}>
              <div className="row"><strong>{r.host}</strong><code>{r.line}</code></div>
              {r.bad ? <Notice>{r.bad}</Notice> : r.answer?.kind === "output" && <pre tabIndex={0}>{r.answer.text || "No output."}</pre>}
            </article>
          ))}
          <button onClick={() => setResults([])}>Clear</button>
        </>
      )}
    </section>
  );
}

/** Address of the app's own page: its first port that the network can reach. */
function pageOf(r: Running): string | undefined {
  if (!r.online || r.state !== "running" || r.project === "patfixit-fleet") return undefined;
  const port = r.kind === "service" ? /^\d+/.exec(r.ports)?.[0] : /(?:0\.0\.0\.0|\[::\]):(\d+)->\d+\/tcp/.exec(r.ports)?.[1];
  return port && `http${port === "443" || port.endsWith("443") ? "s" : ""}://${r.address}:${port}`;
}

function Everything({ rows, several, can, ask }: { rows: Running[]; several: boolean; can: (n: string) => Action | undefined; ask: (host: Asked["host"], action: string, target: string) => void }) {
  const [search, setSearch] = useState("");
  const [troubled, setTroubled] = useState(false);
  const found = useMemo(() => rows.filter((r) => (!troubled || rank(r) < 2 || !r.online)
    && `${r.name} ${r.image} ${r.host} ${r.customer} ${r.project}`.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name) || a.host.localeCompare(b.host)), [rows, search, troubled]);
  return (
    <>
      <h2>All apps</h2>
      <p>Containers, and apps outside Docker that listen on the network. New ones show up within a minute.</p>
      <div className="row filter">
        <input type="search" aria-label="Search apps" placeholder={several ? "App, server or customer" : "Search"} value={search} onChange={(e) => setSearch(e.target.value)} />
        <label className="check"><input type="checkbox" checked={troubled} onChange={(e) => setTroubled(e.target.checked)} />Not running or unhealthy</label>
      </div>
      <p className="dim" role="status">{found.length} of {rows.length} {rows.length === 1 ? "app" : "apps"}</p>
      <ul className="containers">{found.map((r) => <Row key={`${r.host_id} ${r.kind} ${r.name}`} r={r} can={can} ask={ask} />)}</ul>
    </>
  );
}

function Row({ r, can, ask }: { r: Running; can: (n: string) => Action | undefined; ask: (host: Asked["host"], action: string, target: string) => void }) {
  const [logs, setLogs] = useState(false);
  const fleet = r.project === "patfixit-fleet";
  const control = r.control && r.online && !!can("container.start") && !fleet;
  const names = r.kind === "service" ? serviceActions(true) : r.state === "running" || r.state === "restarting" ? ["container.restart", "container.stop"] : ["container.start"];
  const shown = r.name.replace(/\.service$/, "");
  const page = pageOf(r);
  useEffect(() => { if (!r.online) setLogs(false); }, [r.online]);
  return (
    <li className={r.online ? "" : "old"}>
      <div className="grow"><strong>{shown}</strong><small><a href={`#servers/${r.host_id}`}>{r.host}</a>, {r.image || "outside Docker"}</small></div>
      {r.online ? <ContainerState c={r} /> : <span className="state bad">Server offline</span>}
      <small className="numbers">{r.kind === "service" ? `Port ${r.ports}` : <>{r.cpu !== null && `${r.cpu.toFixed(1)}% CPU`}{r.memory !== null && `, ${size(r.memory)}`}</>}</small>
      {(control || page) && (
        <div className="buttons">
          {page && <a className="button" href={page} target="_blank" rel="noreferrer" aria-label={`Open ${shown} on ${r.host}`}>Open</a>}
          {control && names.map((n) => can(n) && <button key={n} aria-label={`${can(n)!.label} ${shown} on ${r.host}`}
            onClick={() => ask({ id: r.host_id, name: r.host, address: r.address }, n, r.name)}>{can(n)!.label.replace(" service", "")}</button>)}
          {control && r.agent >= 2 && <button aria-expanded={logs} aria-label={`Logs of ${shown} on ${r.host}`} onClick={() => setLogs(!logs)}>{logs ? "Hide logs" : "Logs"}</button>}
        </div>
      )}
      {logs && <Said hostId={r.host_id} line={(n) => (r.kind === "service" ? `journalctl -u ${r.name} -n ${n}` : `docker logs --tail ${n} ${r.name}`)} long />}
    </li>
  );
}
