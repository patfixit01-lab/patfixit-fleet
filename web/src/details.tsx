/** One container or service with everything that helps to see how it is, and the page that solves a problem and checks it. */
import { useCallback, useEffect, useState } from "react";
import { type Action, api, type HostDetails, type Operation, type Problem, type Report, type Running } from "./api";
import { closed, Live, Notes, Question, Said, serviceActions } from "./control";
import { type Ask, pageOf } from "./running";
import { ContainerState } from "./servers";
import { ago, duration, Notice, size, useLoad, when } from "./ui";

type Can = (name: string) => Action | undefined;

export function FixLink({ hostId, problem }: { hostId: number; problem: Problem }) {
  return problem.action ? <a className="button" href={`#command/fix/${hostId}/${encodeURIComponent(problem.key)}`} aria-label={`Fix: ${problem.text}`}>Fix</a> : null;
}

const VIEWS = { logs: "Logs", health: "Health", system: "System", events: "What happened", processes: "Processes" };
const real = (iso: string) => (iso && !iso.startsWith("0001") ? iso : "");

/** In one sentence, what the numbers mean. */
function verdict(r: Report): [string, string] {
  if (r.oom) return ["bad", "It ran out of memory, and the system stopped it."];
  if (r.fault) return ["bad", `Docker says: ${r.fault}`];
  if (r.state === "restarting") return ["bad", `It keeps crashing: ${r.restarts} restarts. The last lines under Logs usually say why.`];
  if (r.state !== "running") return [r.exit_code ? "bad" : "warn", r.exit_code ? `It stopped with error ${r.exit_code}. The last lines under Logs usually say why.` : "It is stopped."];
  if (r.health === "unhealthy") return ["bad", `It runs, but its own check failed ${r.failing} times in a row. See Health.`];
  if (r.health === "starting") return ["warn", "It is starting. Its own check hasn't passed yet."];
  return ["good", r.health === "healthy" ? "It runs, and its own check passes." : "It runs. This app has no check of its own."];
}

export function AppPage({ hostId, name, row, can, ask, done }: { hostId: number; name: string; row?: Running; can: Can; ask: Ask; done: number }) {
  const shown = name.replace(/\.service$/, "");
  const host = row && { id: row.host_id, name: row.host, address: row.address };
  const page = row && pageOf(row), local = !!row && row.kind === "container" && closed(row.ports);
  const up = row?.state === "running" || row?.state === "restarting";
  const names = !row ? [] : row.kind === "service" ? serviceActions(true) : [
    ...(up ? ["container.restart", "container.stop"] : ["container.start"]),
    ...(row.app ? [...(row.database ? [] : [local ? "app.share" : "app.unshare"]), "app.update", "app.remove"] : [])];
  const usable = row && row.control && row.online && row.project !== "patfixit-fleet";
  return (
    <>
      <a href="#command/apps">All apps</a>
      <div className="row head"><h2>{row?.product || shown}</h2>{row && (row.online ? <ContainerState c={row} /> : <span className="state bad">Server offline</span>)}</div>
      {!row && <p>This container isn't on the server any more. New ones show up within a minute.</p>}
      {row && host && (
        <>
          <p className="dim">{shown} on <a href={`#command/manage/${row.host_id}`}>{row.host}</a>, {row.image}{row.notes && <>. <Notes link={row.notes} name={row.product || row.app} /></>}</p>
          <div className="control">
            {page && <a className="button primary" href={page} target="_blank" rel="noreferrer">Open</a>}
            {usable && names.map(can).filter((a): a is Action => !!a && a.since <= row.agent).map((a) => (
              <button key={a.action} title={a.effect} className={a.action === "app.remove" ? "danger" : ""}
                onClick={() => ask(host, a.action, a.target === "app" ? row.app : row.name)}>{a.label}</button>))}
          </div>
          {row.hint && <p className="notice warn">{row.hint}</p>}
          {row.project === "patfixit-fleet" && <p>This is Fleet itself. Its server controls it with <code>install.sh</code>.</p>}
          {row.control && row.online && (row.kind === "service"
            ? <><h3>systemctl status</h3><Said key={`s${done}`} hostId={hostId} line={() => `systemctl status ${row.name}`} />
                <h3>journalctl</h3><Said key={`j${done}`} hostId={hostId} line={(n) => `journalctl -u ${row.name} -n ${n}`} long /></>
            : row.platform === "windows" ? <Said key={done} hostId={hostId} line={(n) => `docker logs --tail ${n} ${row.name}`} long />
            : <Inside key={done} hostId={hostId} name={name} />)}
        </>
      )}
    </>
  );
}

function Inside({ hostId, name }: { hostId: number; name: string }) {
  const [lines, setLines] = useState(200);
  const [view, setView] = useState<keyof typeof VIEWS>("logs");
  const { data: r, error, reload } = useLoad<Report>(`/hosts/${hostId}/containers/${encodeURIComponent(name)}/report?lines=${lines}`, 15);
  if (!r) return error ? <Notice>{error}</Notice> : <p className="dim" role="status">Asking the server</p>;
  const [tone, text] = verdict(r);
  const memory = Number(r.scope.MemoryCurrent), cpu = Number(r.scope.CPUUsageNSec) / 1e9, started = real(r.started_at);
  const facts: [string, string][] = ([
    [r.state === "running" ? "Running for" : "Stopped", r.state === "running" ? started && duration((Date.now() - Date.parse(started)) / 1000) : real(r.finished_at) && ago(r.finished_at)],
    ["Restarts by itself", `${r.restarts}, ${r.policy === "no" ? "never starts by itself" : `policy ${r.policy}`}`],
    ["Memory", memory ? `${size(memory)}${r.memory_limit ? ` of ${size(r.memory_limit)}` : ""}${Number(r.scope.MemoryPeak) ? `, at most ${size(Number(r.scope.MemoryPeak))}` : ""}` : r.memory_limit ? `limit ${size(r.memory_limit)}` : ""],
    ["Processor time", cpu ? duration(Math.max(60, cpu)) : ""],
    ["Created", real(r.created_at) && when(r.created_at)], ["Ports", r.ports.join(", ")], ["Image", r.image],
  ] as [string, string][]).filter(([, v]) => v);
  const command = (c: string) => <p className="dim"><code>{c}</code></p>;
  return (
    <>
      <Notice>{error}</Notice>
      <p className={`notice ${tone}`} role="status">{text}</p>
      <dl className="facts">{facts.map(([k, v]) => <div className="pair" key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <div className="tabs" role="tablist">{(Object.keys(VIEWS) as (keyof typeof VIEWS)[]).map((v) =>
        <button key={v} role="tab" aria-selected={v === view} onClick={() => setView(v)}>{VIEWS[v]}</button>)}</div>
      <div className="logs" role="tabpanel">
        {view === "logs" && <>{command(`docker logs --tail ${lines} ${name}`)}<pre tabIndex={0}>{r.logs || "No messages."}</pre>
          <select aria-label="Lines" value={lines} onChange={(e) => setLines(Number(e.target.value))}>{[50, 200, 500, 2000].map((n) => <option key={n} value={n}>Last {n} lines</option>)}</select></>}
        {view === "health" && (r.checks.length ? <ul className="log">{[...r.checks].reverse().map((c) => (
          <li key={c.at}><time>{when(c.at)}</time><span>{c.text.trim() || "No text"}</span><span className={`state ${c.exit ? "bad" : "good"}`}>{c.exit ? "Failed" : "Passed"}</span></li>))}</ul>
          : <p>This app has no check of its own. Fleet's check, under Discovery, looks whether it answers.</p>)}
        {view === "system" && <>
          {command(`systemctl status ${r.unit.slice(0, 19)}....scope`)}
          <pre tabIndex={0}>{Object.entries(r.scope).map(([k, v]) => `${k}: ${k.startsWith("Memory") ? size(Number(v)) : k === "CPUUsageNSec" ? `${(Number(v) / 1e9).toFixed(1)} s` : v}`).join("\n") || "systemd doesn't know this container. That is normal when it is stopped, or when Docker manages it alone."}</pre>
          {command("systemctl status docker")}
          <pre tabIndex={0}>{Object.entries(r.engine).map(([k, v]) => `${k}: ${v}`).join("\n") || "No answer."}</pre>
          {command("journalctl -u docker -u containerd, only lines about this container, 7 days")}
          <pre tabIndex={0}>{r.journal || "The system log has no message about it. That is a good sign."}</pre></>}
        {view === "events" && <>{command(`docker events --since 24h --filter container=${name}`)}<pre tabIndex={0}>{r.events.split("\n").filter(Boolean).reverse().map((l) => {
          const at = /^(\d+) (.*)$/.exec(l); return at ? `${new Date(Number(at[1]) * 1000).toLocaleString()}  ${at[2]}` : l; }).join("\n") || "Nothing in the last 24 hours. Docker forgets old events when it restarts."}</pre></>}
        {view === "processes" && <>{command(`docker top ${name}`)}<pre tabIndex={0}>{r.processes || "Nothing runs in it."}</pre></>}
        <button onClick={() => reload()}>Load again</button>
      </div>
    </>
  );
}

/** Runs the one action that can solve a problem, then asks the server again until it knows whether it helped. */
export function FixPage({ hostId, problemKey, can }: { hostId: number; problemKey: string; can: Can }) {
  const { data: h, error, reload } = useLoad<HostDetails>(`/hosts/${hostId}`, 4);
  const [first, setFirst] = useState<Problem>();
  const [asked, setAsked] = useState(false);
  const [op, setOp] = useState<string>();
  const [end, setEnd] = useState<number>();
  const [result, setResult] = useState<"fixed" | "still">();
  const now = h?.problems.find((p) => p.key === problemKey);
  useEffect(() => { if (now) setFirst((f) => f ?? now); }, [now]);
  // Fleet's clock, like the times of the reports. The one of this device can be wrong.
  const ended = useCallback(() => { if (op) void api<Operation>("GET", `/operations/${op}`).then((o) => setEnd(Date.parse(o.finished_at ?? o.created_at))); }, [op]);
  const [since, setSince] = useState(0);
  useEffect(() => { if (end) setSince(Date.now()); }, [end]);
  const started = useCallback((id: string) => { setAsked(false); setOp(id); setEnd(undefined); setResult(undefined); }, []);
  const action = first?.action ? can(first.action) : undefined;
  const slow = first?.action === "host.reboot" ? 600 : 120;
  useEffect(() => {
    if (!end || result || !h || !first) return;
    // Only a report from after the action counts. A container that is still starting has not shown anything yet.
    const box = first.action === "container.restart" ? h.containers.find((c) => c.name === first.target) : undefined;
    const fresh = Date.parse((/^(container|docker|integration)/.test(first.key) ? h.containers_at : h.seen_at) ?? "") > end;
    if (h.online && fresh && !now && box?.health !== "starting") setResult("fixed");
    else if (since && Date.now() - since > slow * 1000) setResult("still");
  }, [h, end, since, result, first, now, slow]);
  useEffect(() => {
    if (!end || result) return;
    const look = () => api("POST", `/hosts/${hostId}/refresh`).then(() => reload(true)).catch(() => undefined);
    void look();
    const timer = setInterval(look, 6000);
    return () => clearInterval(timer);
  }, [end, result, hostId, reload]);
  if (!h) return <Notice>{error}</Notice>;
  if (!first) return <><h2>Nothing to fix</h2><p>{h.name} doesn't have this problem any more. <a href={`#command/manage/${hostId}`}>Look at the server</a></p></>;
  const log = first.action === "container.restart" ? (n: number) => `docker logs --tail ${n} ${first.target}` : first.action === "service.restart" ? (n: number) => `journalctl -u ${first.target} -n ${n}` : undefined;
  return (
    <>
      <a href="#overview">Overview</a>
      <div className="row head"><h2>{first.text}</h2><span className="dim">{h.name}</span></div>
      <Notice>{error}</Notice>
      {!op && (action ? <><p>What Fleet can do: <strong>{action.label}{first.target && ` ${first.target}`}</strong>. {action.effect}</p>
        <button className="primary" onClick={() => setAsked(true)}>Fix it</button></>
        : <p>{first.action ? "Your role can't do this. Ask an admin." : "Fleet has no action that solves this."}</p>)}
      {asked && action && <Question host={h} action={action} target={first.target ?? ""} close={() => setAsked(false)} started={started} />}
      {op && <Live key={op} id={op} ended={ended} />}
      {end && !result && <p role="status" className="notice warn">Done. Fleet asks the server whether that solved it.</p>}
      {result === "fixed" && <p role="status" className="notice good"><strong>Fixed.</strong> {h.name} doesn't report this problem any more. Checked {new Date().toLocaleTimeString()}.</p>}
      {result === "still" && <><Notice>That didn't solve it. The log below usually says why.</Notice><button onClick={() => setAsked(true)}>Try again</button></>}
      {result && log && <><h3>Log</h3><Said key={result} hostId={hostId} line={log} long /></>}
      {result && first.action === "container.restart" && <p><a href={`#command/app/${hostId}/${encodeURIComponent(first.target ?? "")}`}>All details of {first.target}</a></p>}
    </>
  );
}
