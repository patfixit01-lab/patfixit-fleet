/** The Phone tab: what is wrong, what you can open, and the few things worth doing with a thumb. */
import { useState } from "react";
import type { Action, Host, HostDetails, Running } from "./api";
import { Said } from "./control";
import { forPhone } from "./phoneorder";
import { type Ask, pageOf } from "./running";
import { ContainerState, rank } from "./servers";
import { useLoad } from "./ui";

type Can = (name: string) => Action | undefined;

export function Phone({ hosts, rows, can, ask }: { hosts: Host[]; rows: Running[]; can: Can; ask: Ask }) {
  return (
    <section className="phone" aria-label="Phone">
      {hosts.filter((h) => h.status !== "waiting").map((h) =>
        <Server key={h.id} host={h} rows={rows.filter((r) => r.host_id === h.id)} can={can} ask={ask} />)}
    </section>
  );
}

function Server({ host, rows, can, ask }: { host: Host; rows: Running[]; can: Can; ask: Ask }) {
  const { data } = useLoad<HostDetails>(`/hosts/${host.id}`);
  const usable = host.control && host.status === "active" && host.online;
  const problems = host.problems.length;
  const backup = usable ? can("apps.backup") : undefined;
  return (
    <>
      <h2><a href={`#servers/${host.id}`}>{host.name}</a></h2>
      <p className="row">
        <span className={`state ${host.online ? "good" : "bad"}`}>{host.online ? "Online" : "Offline"}</span>
        <span className={`state ${problems ? "bad" : "good"}`}>{problems} {problems === 1 ? "problem" : "problems"}</span>
      </p>
      {problems > 0 && <ul>{host.problems.map((p) => <li key={p.key}>{p.text}</li>)}</ul>}
      <ul>{forPhone(rows, rank).map((r) => <App key={r.name} r={r} can={can} ask={ask} />)}</ul>
      <div className="row">
        {backup && <button onClick={() => ask(host, backup.action, "")}>Back up now</button>}
        {data?.ssh.termix && <a className="button" href={data.ssh.termix} target="_blank" rel="noreferrer">Open Termix</a>}
      </div>
    </>
  );
}

function App({ r, can, ask }: { r: Running; can: Can; ask: Ask }) {
  const [more, setMore] = useState(false);
  const [logs, setLogs] = useState(false);
  const shown = r.name.replace(/\.service$/, "");
  const page = pageOf(r);
  const control = r.kind === "container" && r.control && r.online && r.project !== "patfixit-fleet";
  const running = r.state === "running" || r.state === "restarting";
  const act = can(running ? "container.restart" : "container.start");
  const host = { id: r.host_id, name: r.host, address: r.address };
  return (
    <li>
      <div className="line">
        <div className="what"><strong>{r.product || shown}</strong>{r.product && <small>{shown}</small>}</div>
        {r.online ? <ContainerState c={r} /> : <span className="state bad">Server offline</span>}
        {page && <a className="button primary" href={page} target="_blank" rel="noreferrer" aria-label={`Open ${shown}`}>Open</a>}
        {control && !running && act && <button aria-label={`${act.label} ${shown}`} onClick={() => ask(host, act.action, r.name)}>{act.label}</button>}
        {control && <button aria-expanded={more} aria-label={`More for ${shown}`} onClick={() => setMore(!more)}>⋯</button>}
      </div>
      {more && control && (
        <div className="row">
          {running && act && <button onClick={() => ask(host, act.action, r.name)}>{act.label}</button>}
          {r.agent >= 2 && <button aria-expanded={logs} onClick={() => setLogs(!logs)}>{logs ? "Hide logs" : "Logs"}</button>}
        </div>
      )}
      {more && logs && <Said hostId={r.host_id} line={(n) => `docker logs --tail ${n} ${r.name}`} long />}
    </li>
  );
}
