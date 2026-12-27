/** The command center: one action on many servers. */
import { useEffect, useRef, useState } from "react";
import { type Action, api, type Host, type Operation } from "./api";
import { Status } from "./control";
import { useFreshCode } from "./fresh";
import { Form, Notice, useLoad } from "./ui";

export const NAMES = ["apps.check", "host.diagnose", "apps.backup", "apps.verify", "system.check", "apps.update", "system.update", "host.cleanup"];
const QUICK = ["apps.check", "host.diagnose", "apps.backup", "apps.update", "host.cleanup"];
const IN_TURN = ["apps.update", "system.update", "host.cleanup"];
// These actions belong to patfixit.sh, which runs on Linux only.
const usableHost = (h: Host) => h.platform !== "windows" && h.control && h.status === "active" && h.online;
type Answer = Operation | { host_id: number; error: string };

export function byCustomer(hosts: Host[]): [string, Host[]][] {
  const groups = new Map<string, Host[]>();
  for (const h of [...hosts].sort((a, b) => a.name.localeCompare(b.name))) groups.set(h.customer, [...(groups.get(h.customer) ?? []), h]);
  return [...groups].sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));
}

/** On the overview: the everyday actions, one click away. */
export function QuickActions({ hosts, admin }: { hosts: Host[]; admin: boolean }) {
  const { data: actions } = useLoad<Action[]>("/actions");
  const usable = QUICK.map((n) => actions?.find((a) => a.action === n)).filter((a): a is Action => !!a);
  const active = hosts.filter((h) => h.status === "active");
  const lookOnly = active.filter((h) => !h.control);
  if (!usable.length || !active.length) return null;
  return (
    <>
      <h2>Control</h2>
      {lookOnly.length > 0 && (
        <div className="notice warn row">
          <span>{lookOnly.length === active.length ? "Fleet can only look at your servers so far." : `Look only: ${lookOnly.map((h) => h.name).join(", ")}.`}
            {" "}To control {lookOnly.length === 1 ? "it" : "them"}, connect again with "Look and control".</span>
          {admin && <a className="button" href="#servers/add">Switch on control</a>}
        </div>
      )}
      {lookOnly.length < active.length && (
        <section className="control" aria-label="Control all servers">
          {usable.map((a) => <a key={a.action} className="button" href={`#command/${a.action}`}>{a.label}</a>)}
        </section>
      )}
    </>
  );
}

export function ManyServers({ start }: { start: string }) {
  const { data: hosts, error } = useLoad<Host[]>("/hosts", 10);
  const { data: actions } = useLoad<Action[]>("/actions");
  const [chosen, setChosen] = useState<number[]>([]);
  const [name, setName] = useState(NAMES.includes(start) ? start : "apps.check");
  const { field, guard } = useFreshCode();
  const filled = useRef(false);  // coming from the overview: every server is chosen already
  useEffect(() => {
    if (!hosts || filled.current) return;
    filled.current = true;
    if (start) setChosen(hosts.filter(usableHost).map((h) => h.id));
  }, [hosts, start]);
  const [answers, setAnswers] = useState<Answer[]>();
  const ready = hosts?.filter(usableHost) ?? [];
  const usable = NAMES.map((n) => actions?.find((a) => a.action === n)).filter((a): a is Action => !!a);
  const picked = chosen.filter((id) => ready.some((h) => h.id === id));
  const toggle = (ids: number[], on: boolean) => setChosen((c) => (on ? [...new Set([...c, ...ids])] : c.filter((x) => !ids.includes(x))));
  const run = () => guard(async () => setAnswers(await api<Answer[]>("POST", "/operations", { action: name, host_ids: picked })));
  if (answers) return <Results answers={answers} hosts={hosts ?? []} back={() => setAnswers(undefined)} />;
  return (
    <>
      <Notice>{error}</Notice>
      <p>Run one action on many servers. Restarting and switching off stay on the page of each server, so that nobody stops all of them by mistake.</p>
      {hosts && actions && !usable.length ? <p>Your role can only look.</p> : hosts && !ready.length ? (
        <p>No server is online that Fleet may control. Connect one under Servers with "Look and control".</p>
      ) : (
        <Form action={run} submit={`Run on ${picked.length} ${picked.length === 1 ? "server" : "servers"}`} disabled={!picked.length}>
          <fieldset>
            <legend>Action</legend>
            {usable.map((a) => (
              <label key={a.action} className="check"><input type="radio" name="action" checked={name === a.action} onChange={() => setName(a.action)} />
                <span><strong>{a.label}</strong><small>{a.effect}{IN_TURN.includes(a.action) && " One server after the other. It stops when one fails."}</small></span></label>
            ))}
          </fieldset>
          {byCustomer(ready).map(([customer, group]) => {
            const ids = group.map((h) => h.id);
            return (
              <fieldset key={customer}>
                <legend>{customer || "Without a customer"}</legend>
                {group.length > 1 && <label className="check"><input type="checkbox" checked={ids.every((i) => picked.includes(i))}
                  onChange={(e) => toggle(ids, e.target.checked)} />All {group.length} servers</label>}
                {group.map((h) => <label key={h.id} className="check"><input type="checkbox" checked={picked.includes(h.id)}
                  onChange={(e) => toggle([h.id], e.target.checked)} /><span>{h.name}<small>{h.address}</small></span></label>)}
              </fieldset>
            );
          })}
          {field}
        </Form>
      )}
    </>
  );
}

function Results({ answers, hosts, back }: { answers: Answer[]; hosts: Host[]; back: () => void }) {
  const batch = answers.map((a) => ("batch" in a ? a.batch : "")).find(Boolean) ?? "none";
  const { data } = useLoad<Operation[]>(`/operations?batch=${batch}`, 2);
  const label = answers.map((a) => ("label" in a ? a.label : "")).find(Boolean);
  return (
    <>
      <h2>{label ?? "Nothing was started"}</h2>
      <ul className="list">
        {answers.map((a) => {
          const now = data?.find((o) => o.host_id === a.host_id) ?? ("id" in a ? a : undefined);
          return (
            <li key={a.host_id}>
              <div className="grow"><strong>{hosts.find((h) => h.id === a.host_id)?.name ?? "Server"}</strong>
                <small>{"error" in a ? a.error : now?.note}</small></div>
              {now ? <><Status op={now} /><a className="button" href={`#activity/${now.id}`}>Output</a></> : <span className="state bad">Not started</span>}
            </li>
          );
        })}
      </ul>
      <button className="spaced" onClick={back}>Run something else</button>
    </>
  );
}
