/** Two tabs of the command center: the command line, and everything that runs on all servers. */
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { type Action, api, type Host, type Running, type Said as Answer } from "./api";
import { canBeChosen, ChosenBar, keyOf } from "./chosen";
import { closed, Said, serviceActions } from "./control";
import { ContainerState, rank } from "./servers";
import { message, Notice, size, useLoad } from "./ui";

export type Ask = (host: Pick<Host, "id" | "name" | "address">, action: string, target: string) => void;
type Can = (name: string) => Action | undefined;

interface Result { id: number; line: string; host: string; answer?: Answer; bad?: string }

export function CommandLine({ hosts, ask }: { hosts: Host[]; ask: Ask }) {
  const { data: help } = useLoad<{ command: string; what: string; group: string }[]>("/console");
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
  const windows = hosts.some((h) => h.platform === "windows"), linux = hosts.some((h) => h.platform !== "windows");
  const groups = [...new Set(help?.map((x) => x.group))].filter((g) => (g === "Windows" ? windows : linux));
  const run = async (text: string) => {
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
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); void run(line.trim()); }}>
        <input ref={input} aria-label="Command" value={line} onChange={(e) => setLine(e.target.value)} placeholder={hosts.length === 1 ? `Command for ${hosts[0]!.name}, such as docker ps` : "docker ps"}
          autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} maxLength={300}
          onKeyDown={(e) => { if (e.key === "ArrowUp") { e.preventDefault(); recall(-1); } else if (e.key === "ArrowDown") { e.preventDefault(); recall(1); } }} />
        <button className="primary" disabled={busy}>{busy ? "Running" : "Run"}</button>
      </form>
      <Notice>{bad}</Notice>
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
      <h3>Common commands</h3>
      <p className="dim">One click runs it. With NAME, type the name first. What changes something asks before. This isn't a full shell.</p>
      <div className="groups">{groups.map((g) => (
        <section key={g} aria-label={g} className="control"><h3>{g}</h3>{help!.filter((x) => x.group === g).map((x) => (
          <button key={x.command} type="button" className="command" title={x.what} disabled={busy} onClick={() => {
            if (x.command.includes("NAME")) { setLine(x.command.replace("NAME", "")); input.current?.focus(); } else { input.current?.scrollIntoView({ block: "center" }); void run(x.command); }
          }}><code>{x.command}</code><small>{x.what}</small></button>))}</section>
      ))}</div>
    </section>
  );
}

/** Address of the app's own page: its first port that the network can reach. */
export function pageOf(r: Running): string | undefined {
  if (!r.online || r.state !== "running" || r.project === "patfixit-fleet") return undefined;
  const port = r.kind === "service" ? /^\d+/.exec(r.ports)?.[0] : /(?:0\.0\.0\.0|\[::\]):(\d+)->\d+\/tcp/.exec(r.ports)?.[1];
  return port && `http${port === "443" || port.endsWith("443") ? "s" : ""}://${r.address}:${port}`;
}

const MANY = 100;  // more rows at once make a phone slow

export function Everything({ rows, several, can, ask }: { rows: Running[]; several: boolean; can: Can; ask: Ask }) {
  const [search, setSearch] = useState("");
  const [troubled, setTroubled] = useState(false);
  const [server, setServer] = useState("");
  const [whole, setWhole] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const servers = [...new Map(rows.map((r) => [r.host_id, r.host]))];
  const found = useMemo(() => rows.filter((r) => (!troubled || rank(r) < 2 || !r.online) && (!server || r.host_id === Number(server))
    && `${r.name} ${r.product} ${r.image} ${r.host} ${r.customer} ${r.project}`.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name) || a.host.localeCompare(b.host)), [rows, search, troubled, server]);
  return (
    <>
      <p>Containers, and apps outside Docker that listen on the network. New ones show up within a minute.</p>
      <div className="row filter">
        <input type="search" aria-label="Search apps" placeholder={several ? "App, server or customer" : "Search"} value={search} onChange={(e) => setSearch(e.target.value)} />
        {servers.length > 1 && <select aria-label="Server" value={server} onChange={(e) => setServer(e.target.value)}><option value="">All servers</option>
          {servers.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>}
        <label className="check"><input type="checkbox" checked={troubled} onChange={(e) => setTroubled(e.target.checked)} />Not running or unhealthy</label>
      </div>
      <p className="dim" role="status">{found.length} of {rows.length} {rows.length === 1 ? "app" : "apps"}</p>
      {chosen.length > 0 && <ChosenBar rows={rows.filter((r) => chosen.includes(keyOf(r)) && canBeChosen(r, can))} can={can} clear={() => setChosen([])}
        all={() => setChosen((c) => [...new Set([...c, ...found.filter((r) => canBeChosen(r, can)).map(keyOf)])])} />}
      <ul className="containers">{(whole ? found : found.slice(0, MANY)).map((r) => <Row key={keyOf(r)} r={r} can={can} ask={ask} chosen={chosen.includes(keyOf(r))}
        choose={(on) => setChosen((c) => (on ? [...c, keyOf(r)] : c.filter((k) => k !== keyOf(r))))} />)}</ul>
      {!whole && found.length > MANY && <button onClick={() => setWhole(true)}>Show all {found.length}</button>}
    </>
  );
}

function Row({ r, can, ask, chosen, choose }: { r: Running; can: Can; ask: Ask; chosen: boolean; choose: (on: boolean) => void }) {
  const [logs, setLogs] = useState(false);
  const fleet = r.project === "patfixit-fleet";
  const control = r.control && r.online && !!can("container.start") && !fleet;
  const names = r.kind === "service" ? serviceActions(true) : r.state === "running" || r.state === "restarting" ? ["container.restart", "container.stop"] : ["container.start"];
  const shown = r.name.replace(/\.service$/, "");
  const page = pageOf(r);
  const local = r.kind === "container" && r.online && closed(r.ports) && !fleet;
  const share = local && control && r.app && !r.database && (can("app.share")?.since ?? 99) <= r.agent ? can("app.share") : undefined;
  useEffect(() => { if (!r.online) setLogs(false); }, [r.online]);
  return (
    <li className={r.online ? "" : "old"}>
      <div className="grow">{canBeChosen(r, can) && <input type="checkbox" className="choose" aria-label={`Choose ${shown} on ${r.host}`} checked={chosen} onChange={(e) => choose(e.target.checked)} />}
        {control ? <a href={`#command/app/${r.host_id}/${encodeURIComponent(r.name)}`}><strong>{r.product || shown}</strong></a> : <strong>{r.product || shown}</strong>}<small><a href={`#servers/${r.host_id}`}>{r.host}</a>, {r.product && `${shown}, `}{r.image || "outside Docker"}</small></div>
      {r.online ? <ContainerState c={r} /> : <span className="state bad">Server offline</span>}
      <small className="numbers">{r.kind === "service" ? `Port ${r.ports}` : <>{r.cpu !== null && `${r.cpu.toFixed(1)}% CPU`}{r.memory !== null && `, ${size(r.memory)}`}</>}</small>
      {(control || page) && (
        <div className="buttons">
          {page && <a className="button" href={page} target="_blank" rel="noreferrer" aria-label={`Open ${shown} on ${r.host}`}>Open</a>}
          {share && <button className="primary" aria-label={`${share.label} ${r.app} on ${r.host}`} onClick={() => ask({ id: r.host_id, name: r.host, address: r.address }, share.action, r.app)}>{share.label}</button>}
          {control && names.map((n) => can(n) && <button key={n} aria-label={`${can(n)!.label} ${shown} on ${r.host}`}
            onClick={() => ask({ id: r.host_id, name: r.host, address: r.address }, n, r.name)}>{can(n)!.label.replace(" service", "")}</button>)}
          {control && r.agent >= 2 && <button aria-expanded={logs} aria-label={`Logs of ${shown} on ${r.host}`} onClick={() => setLogs(!logs)}>{logs ? "Hide logs" : "Logs"}</button>}
          {control && <a className="button" href={`#command/app/${r.host_id}/${encodeURIComponent(r.name)}`} aria-label={`Details of ${shown} on ${r.host}`}>Details</a>}
        </div>
      )}
      {local && <small className="wide">{r.database ? "Only this server can reach it, for safety." : "Only this server can open it so far."}</small>}
      {logs && <Said hostId={r.host_id} line={(n) => (r.kind === "service" ? `journalctl -u ${r.name} -n ${n}` : `docker logs --tail ${n} ${r.name}`)} long />}
    </li>
  );
}
