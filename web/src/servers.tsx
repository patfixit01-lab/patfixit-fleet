import { useEffect, useState } from "react";
import { api, type Container, type Customer, type Host, type HostDetails, type Me } from "./api";
import { adminApi } from "./fresh";
import { Apps, ContainerButtons, ControlArea, Services } from "./control";
import { byCustomer } from "./several";
import { FixLink } from "./details";
import { SshButton } from "./ssh";
import { newer, until } from "./newer";
import { ago, duration, Field, Form, message, Notice, size, useLoad, when } from "./ui";

const level = (percent: number, warn = 85, bad = 95) => (percent >= bad ? "bad" : percent >= warn ? "warn" : "");

function Bar({ label, percent, text }: { label: string; percent: number | null; text?: string }) {
  const shown = percent === null ? "Measuring" : text ?? `${Math.round(percent)}%`;
  return (
    <div className="bar">
      <span>{label}</span><span>{shown}</span>
      <progress className={level(percent ?? 0)} max={100} value={percent ?? 0} aria-label={label} />
    </div>
  );
}

export function State({ host }: { host: Host }) {
  const worst = host.problems[0]?.level;
  const [tone, text] = host.status === "waiting" ? ["warn", "Waiting"] : host.status === "blocked" ? ["bad", "Blocked"]
    : host.online ? (worst === "critical" ? ["bad", "Problem"] : worst === "warning" ? ["warn", "Warning"] : ["good", "Online"])
    : host.seen_at || host.error ? ["bad", "Offline"] : ["", "Connecting"];
  return <span className={`state ${tone}`}>{text}</span>;
}

export function HostGrid({ hosts }: { hosts: Host[] }) {
  return (
    <div className="hosts">
      {hosts.map((h) => (
        <a key={h.id} className={`host ${h.online ? "" : "old"}`} href={`#servers/${h.id}`}>
          <span className="row"><strong>{h.name}</strong><State host={h} /></span>
          <small>{h.customer && `${h.customer}, `}{h.address}{h.system && `, ${h.system.model || h.system.os}`}</small>
          {h.system ? (
            <>
              <Bar label="CPU" percent={h.system.cpu} />
              <Bar label="Memory" percent={h.system.memory} />
              <Bar label="Disk" percent={h.system.disk} />
              <small>
                {!h.online && h.seen_at ? `Last seen ${ago(h.seen_at)}` : [`Up ${duration(h.system.uptime)}`,
                  h.system.temperature !== null && `${Math.round(h.system.temperature)} °C`,
                  h.containers_total !== null && h.docker === "ok" && `${h.containers_running} of ${h.containers_total} containers`,
                ].filter(Boolean).join(", ")}
              </small>
            </>
          ) : <small>{h.error || "First check is running"}</small>}
        </a>
      ))}
    </div>
  );
}

export function ServersPage({ me, detail }: { me: Me; detail: string }) {
  if (detail === "add" && me.role === "admin") return <AddServer />;
  if (/^\d+$/.test(detail)) return <Details id={Number(detail)} admin={me.role === "admin"} operator={me.role !== "viewer"} />;
  return <List admin={me.role === "admin"} />;
}

function List({ admin }: { admin: boolean }) {
  const { data, error, reload } = useLoad<Host[]>("/hosts", 5);
  const [search, setSearch] = useState("");
  const connected = data?.filter((h) => h.status !== "waiting") ?? [];
  const found = connected.filter((h) => `${h.name} ${h.customer} ${h.address}`.toLowerCase().includes(search.toLowerCase()));
  const groups = byCustomer(found);
  return (
    <>
      <div className="row head"><h1>Servers</h1>{admin && <a className="button primary" href="#servers/add">Add server</a>}</div>
      <Notice>{error}</Notice>
      <WaitingHosts hosts={data?.filter((h) => h.status === "waiting") ?? []} reload={reload} />
      {admin && <UpdatePrograms hosts={connected.filter((h) => h.problems.some((p) => p.action === "agent.update"))} />}
      {connected.length > 3 && <input type="search" aria-label="Search servers" placeholder="Name, customer or address" value={search}
        onChange={(e) => setSearch(e.target.value)} />}
      {groups.map(([customer, hosts]) => (
        <section key={customer}>
          {connected.some((h) => h.customer) && <h2>{customer || "Without a customer"}</h2>}
          <HostGrid hosts={hosts} />
        </section>
      ))}
      {data && !connected.length && <p>No server is connected yet.</p>}
      {connected.length > 0 && !found.length && <p>Nothing found.</p>}
    </>
  );
}

function UpdatePrograms({ hosts }: { hosts: Host[] }) {
  const [told, setTold] = useState<{ kind: "warn" | "bad"; text: string }>();
  const update = async () => {
    setTold(undefined);
    try {
      const answers = await adminApi<{ error?: string }[]>("POST", "/operations", { action: "agent.update", host_ids: hosts.map((h) => h.id) });
      const refused = answers.filter((a) => a.error);
      if (refused.length) setTold({ kind: "warn", text: `Not started on ${refused.length}: ${refused[0]!.error}` });
      else location.hash = "#activity";
    } catch (e) { setTold({ kind: "bad", text: message(e) }); }
  };
  if (!hosts.length) return null;
  return (
    <>
      <Notice kind={told?.kind}>{told?.text}</Notice>
      <p>Fleet's program is older on {hosts.length === 1 ? hosts[0]!.name : `${hosts.length} servers`}.{" "}
        <button onClick={update}>Update it</button></p>
      <p><small>One server after the other. Each checks your signature first, and a failure stops the rest.</small></p>
    </>
  );
}

function WaitingHosts({ hosts, reload }: { hosts: Host[]; reload: () => Promise<void> }) {
  const [bad, setBad] = useState("");
  const act = async (method: string, path: string) => {
    try { await adminApi(method, path); setBad(""); } catch (e) { setBad(message(e)); }
    await reload();
  };
  if (!hosts.length) return <Notice>{bad}</Notice>;
  return (
    <section className="waiting">
      <h2>Waiting for approval</h2>
      <Notice>{bad}</Notice>
      <ul className="list">
        {hosts.map((h) => (
          <li key={h.id}>
            <div className="grow"><strong>{h.name}</strong><small>{h.control ? "Look and control" : "Look only"}, {h.address}, asked {h.created_at && when(h.created_at)}</small>
              <small className="code">{h.fingerprint}</small></div>
            <button className="primary" onClick={() => act("POST", `/hosts/${h.id}/approve`)}>Approve</button>
            <button onClick={() => act("DELETE", `/hosts/${h.id}`)}>Refuse</button>
          </li>
        ))}
      </ul>
      <p className="dim">The fingerprint should be the same as the one that the command showed on the server.</p>
    </section>
  );
}

export function Copy({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return <button onClick={async () => { try { await navigator.clipboard.writeText(text); setDone(true); } catch { setDone(false); } }}>
    {done ? "Copied" : "Copy"}</button>;
}

function AddServer() {
  const [join, setJoin] = useState<{ code: string; command: string; expires_at: string }>();
  const [bad, setBad] = useState("");
  const [control, setControl] = useState(true);
  const [windows, setWindows] = useState(false);
  const [customer, setCustomer] = useState("");
  const customers = useLoad<Customer[]>("/customers");
  const { data, reload } = useLoad<Host[]>("/hosts", 3);
  const [known, setKnown] = useState<number[]>();
  const make = async () => { try { setJoin(await adminApi("POST", "/hosts/join-code", { control, platform: windows ? "windows" : "linux", customer })); setBad(""); } catch (e) { setBad(message(e)); } };
  const cancel = async () => { try { await api("DELETE", "/hosts/join-code"); setJoin(undefined); setBad(""); } catch (e) { setBad(message(e)); } };
  useEffect(() => { if (data && !known) setKnown(data.filter((h) => h.status !== "waiting").map((h) => h.id)); }, [data, known]);
  const waiting = data?.filter((h) => h.status === "waiting") ?? [];
  const fresh = data?.filter((h) => h.status !== "waiting" && known && !known.includes(h.id)) ?? [];
  return (
    <>
      <a href="#servers">All servers</a>
      <h1>Add server</h1>
      <Notice>{bad}</Notice>
      {!join ? (
        <>
          <fieldset>
            <legend>Which system does it run?</legend>
            <label className="check"><input type="radio" name="system" checked={!windows} onChange={() => setWindows(false)} />
              <span><strong>Linux</strong><small>With SSH and Python 3.9 or later.</small></span></label>
            <label className="check"><input type="radio" name="system" checked={windows} onChange={() => setWindows(true)} />
              <span><strong>Windows</strong><small>Server 2019 or later, Windows 10 or 11. Not a domain controller.</small></span></label>
          </fieldset>
          <fieldset>
            <legend>What may Fleet do on it?</legend>
            <label className="check"><input type="radio" name="control" checked={control} onChange={() => setControl(true)} />
              <span><strong>Look and control</strong><small>{windows ? "Also start, stop and restart services and containers, and restart the server. A fixed list of actions."
                : "Also start, stop and update containers and apps, back up, restart the server. A fixed list of actions, run as root."}</small></span></label>
            <label className="check"><input type="radio" name="control" checked={!control} onChange={() => setControl(false)} />
              <span><strong>Look only</strong><small>Load, memory, disk, services and containers. It can't change anything.</small></span></label>
          </fieldset>
          <Field label="Customer (optional)" value={customer} onChange={(e) => setCustomer(e.target.value)} maxLength={60} list="join-customers"
            hint="Whose server it is. Two customers can each have a server at the same address." />
          <datalist id="join-customers">{customers.data?.map((c) => <option key={c.id} value={c.name} />)}</datalist>
          <p><small>Fleet can reach a server only when its address leads to that server from Fleet. Two identical private networks
            need their own addresses, for example with a VPN such as Tailscale on each server.</small></p>
          <p>It has to be on the same network or VPN as Fleet.{windows && " If Windows' own SSH server is off, the command switches it on and lets only Fleet in."}</p>
          <button className="primary" onClick={make}>Make a join code</button>
        </>
      ) : (
        <ol className="steps">
          <li><h2>{windows ? "Run this on the server, in PowerShell as administrator" : "Run this on the server"}</h2><pre>{join.command}</pre><Copy text={join.command} /></li>
          <li><h2>Type this code when it asks</h2><p className="bigcode">{join.code}</p>
            <p className="dim">It works once, until {new Date(join.expires_at).toLocaleTimeString(undefined, { timeStyle: "short" })}.
              <button className="link inline" onClick={make}>Make a new code</button>
              <button className="link inline" onClick={cancel}>Cancel this code</button></p></li>
          <li><h2>Approve it here</h2>
            {waiting.length ? <WaitingHosts hosts={waiting} reload={reload} /> : !fresh.length && <p role="status">Waiting for the server.</p>}
            {fresh.length > 0 && <HostGrid hosts={fresh} />}
          </li>
        </ol>
      )}
    </>
  );
}

/** embedded: inside the command center, with the list of servers above it. */
export function Details({ id, admin, operator, embedded = false }: { id: number; admin: boolean; operator: boolean; embedded?: boolean }) {
  const { data: h, error, reload } = useLoad<HostDetails>(`/hosts/${id}`, 5);
  const [looking, setLooking] = useState(false);
  const [ask, setAsk] = useState(false);
  const [bad, setBad] = useState("");
  const [search, setSearch] = useState("");
  if (!h) return <><a href="#servers">All servers</a><Notice>{error}</Notice></>;
  const s = h.system;
  const remove = async () => {
    try { await adminApi("DELETE", `/hosts/${id}`); location.hash = "servers"; } catch (e) { setBad(message(e)); }
  };
  const look = async () => {
    setLooking(true);
    try { await api("POST", `/hosts/${id}/refresh`); const before = h.containers_at ?? new Date(0).toISOString();
      await until(async () => newer((await api<HostDetails>("GET", `/hosts/${id}`, undefined, true)).containers_at, before), () => true, 15_000);
      await reload(); setBad(""); } catch (e) { setBad(message(e)); }
    setLooking(false);
  };
  const containers = h.containers.filter((c) => `${c.name} ${c.image} ${c.project}`.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
  return (
    <>
      {!embedded && <a href="#servers">All servers</a>}
      <div className="row head">{embedded ? <h2>{h.name}</h2> : <h1>{h.name}</h1>}<State host={h} />
        {operator && h.status === "active" && <button disabled={looking} onClick={look}>{looking ? "Looking" : "Look now"}</button>}
        <SshButton host={h} admin={admin} /></div>
      <Notice>{error || bad}</Notice>
      <ControlArea host={h}>
        {h.problems.length > 0 && <ul className="log">{h.problems.map((p) =>
          <li key={p.text} className={`problem two ${p.level}`}><span>{p.text}</span><FixLink hostId={h.id} problem={p} /></li>)}</ul>}
        {h.status === "blocked" && <p>If you installed this server again, that is normal: connect it again with "Add server". If you
          didn't, someone else may be answering at this address.</p>}
        {!h.online && h.seen_at && <p className="dim">These are old numbers, from {when(h.seen_at)}.</p>}
        {s && (
          <>
            <div className="columns">
              <section>
                <Bar label="CPU" percent={s.cpu} />
                <Bar label="Memory" percent={s.memory} text={`${size(s.memory_used)} of ${size(s.memory_total)}`} />
                {s.swap_total > 0 && <Bar label="Swap" percent={(100 * s.swap_used) / s.swap_total} text={`${size(s.swap_used)} of ${size(s.swap_total)}`} />}
                {s.disks.map((d) => <Bar key={d.mount} label={`Disk ${d.mount}`} percent={d.percent} text={`${size(d.free)} free`} />)}
              </section>
              <dl>
                <dt>Address</dt><dd>{h.address}</dd>
              <dt>Last answer</dt><dd>{h.seen_at ? when(h.seen_at) : "None yet"}</dd>
              <dt>Fleet's program</dt><dd>Version {h.agent}, {h.control ? "look and control" : "look only"}</dd>
                <dt>System</dt><dd>{s.os}{s.model && `, ${s.model}`}</dd>
                <dt>Kernel</dt><dd>{s.kernel}, {s.arch}</dd>
                <dt>Up</dt><dd>{duration(s.uptime)}</dd>
                {h.platform === "windows" ? <><dt>Processor</dt><dd>{s.cores} {s.cores === 1 ? "core" : "cores"}</dd></>
                : <><dt>Load</dt><dd>{s.load} on {s.cores} {s.cores === 1 ? "core" : "cores"}</dd></>}
                {s.temperature !== null && <><dt>Temperature</dt><dd>{Math.round(s.temperature)} °C</dd></>}
                {s.rx !== null && s.tx !== null && <><dt>Network</dt><dd>{size(s.rx)}/s in, {size(s.tx)}/s out</dd></>}
              </dl>
            </div>
            <h2>Last 24 hours</h2>
            <History id={h.id} />
          </>
        )}
        {h.online && <Apps host={h} />}
        <h2>Containers</h2>
        {h.docker === "ok" && h.containers.length > 0 ? (
          <>
            {h.containers.length > 8 && <input type="search" aria-label="Search containers" placeholder="Search" value={search}
              onChange={(e) => setSearch(e.target.value)} />}
            <ul className="containers">{containers.map((c) => <ContainerRow key={c.name} c={c} hostId={h.id} />)}</ul>
            {h.containers_at && <p className="dim">Checked {when(h.containers_at)}, every 30 seconds while the server is online.</p>}
          </>
        ) : <p>{h.docker === "ok" ? "Docker runs, without any container." : h.docker === "missing" ? "Docker isn't installed on this server."
          : h.docker ? "Docker is installed but doesn't answer." : "Not checked yet."}</p>}
      <Services host={h} />
      </ControlArea>
      {admin && (
        <>
          <NameAndCustomer host={h} />
          <h2>Disconnect</h2>
          <p>Fleet forgets this server and its history. Then remove Fleet's access there:</p>
          <pre>{h.platform === "windows" ? "powershell -ExecutionPolicy Bypass -File C:\\ProgramData\\patfixit-fleet\\remove.ps1" : "sudo /usr/local/lib/patfixit-fleet/remove"}</pre>
          {ask ? <button className="danger" onClick={remove}>Really remove {h.name}</button> : <button onClick={() => setAsk(true)}>Remove from Fleet</button>}
        </>
      )}
    </>
  );
}

function NameAndCustomer({ host }: { host: Host }) {
  const [name, setName] = useState(host.name);
  const [customer, setCustomer] = useState(host.customer);
  const [done, setDone] = useState("");
  const { data } = useLoad<Customer[]>("/customers");
  return (
    <>
      <h2>Name and customer</h2>
      <Form submit="Save" action={async () => { setDone(""); await adminApi("PATCH", `/hosts/${host.id}`, { name, customer }); setDone("Saved."); }}>
        <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={64} required />
        <Field label="Customer" value={customer} onChange={(e) => setCustomer(e.target.value)} maxLength={60} list="customers"
          hint="Decides which users see this server. A new name makes a new customer." />
        <datalist id="customers">{data?.map((c) => <option key={c.id} value={c.name} />)}</datalist>
        <Notice kind="good">{done}</Notice>
      </Form>
    </>
  );
}

export const rank = (c: Container) => (c.health === "unhealthy" || c.state === "restarting" ? 0 : c.state !== "running" ? 1 : 2);

function ContainerRow({ c, hostId }: { c: Container; hostId: number }) {
  return (
    <li>
      <div className="grow"><a href={`#command/app/${hostId}/${c.name}`}><strong>{c.name}</strong></a><small>{c.image}</small></div>
      <ContainerState c={c} />
      <small className="numbers">{c.cpu !== null && `${c.cpu.toFixed(1)}% CPU`}{c.memory !== null && `, ${size(c.memory)}`}
        {c.restarts > 0 && `, ${c.restarts} restarts`}</small>
      {c.ports && <small className="ports">{c.ports}</small>}
      <ContainerButtons c={c} hostId={hostId} />
    </li>
  );
}

export function ContainerState({ c }: { c: Container }) {
  const tone = rank(c) === 0 ? "bad" : c.state !== "running" ? "" : "good";
  const text = c.health === "unhealthy" ? "Unhealthy" : c.state === "running" ? (c.health === "healthy" ? "Healthy" : "Running")
    : c.state === "exited" ? `Stopped${c.exit_code ? `, error ${c.exit_code}` : ""}` : c.state;
  return <span className={`state ${tone}`}>{text}</span>;
}

function History({ id }: { id: number }) {
  const { data: rows } = useLoad<(number | null)[][]>(`/hosts/${id}/history`, 60);
  if (!rows) return <p className="dim">Loading</p>;
  if (rows.length < 3) return <p>The chart starts after a few minutes.</p>;
  const end = Date.now() / 1000, start = Math.max(end - 86400, rows[0]![0]!), w = 800, hgt = 160;
  const x = (t: number) => ((t - start) / (end - start || 1)) * w;
  // A gap of more than 3 minutes means that nobody was looking. The line stops there.
  const line = (column: number) => rows.map((r, i) => {
    const v = r[column];
    if (v == null) return "";
    const joined = i > 0 && rows[i - 1]![column] != null && r[0]! - rows[i - 1]![0]! < 180;
    return `${joined ? "L" : "M"}${x(r[0]!).toFixed(1)} ${(hgt - (v / 100) * hgt).toFixed(1)}`;
  }).join("");
  const last = rows[rows.length - 1]!;
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${w} ${hgt}`} preserveAspectRatio="none" role="img"
        aria-label={`CPU now ${last[1] ?? "unknown"}%, memory now ${last[2] ?? "unknown"}%`}>
        {[0, 50, 100].map((v) => <line key={v} x1="0" x2={w} y1={hgt - (v / 100) * hgt} y2={hgt - (v / 100) * hgt} />)}
        <path className="memory" d={line(2)} /><path className="cpu" d={line(1)} />
      </svg>
      <figcaption><span>{new Date(start * 1000).toLocaleTimeString(undefined, { timeStyle: "short" })}</span>
        <span><i className="cpu" />CPU <i className="memory" />Memory, 0 to 100%</span><span>Now</span></figcaption>
    </figure>
  );
}
