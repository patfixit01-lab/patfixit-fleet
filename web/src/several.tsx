/** The command center: one action on many servers. */
import { useState } from "react";
import { type Action, api, ApiError, type Host, type Operation } from "./api";
import { Status } from "./control";
import { Field, Form, Notice, useLoad } from "./ui";

const NAMES = ["apps.check", "host.diagnose", "apps.backup", "apps.update", "host.cleanup"];
const IN_TURN = ["apps.update", "host.cleanup"];
type Answer = Operation | { host_id: number; error: string };

export function byCustomer(hosts: Host[]): [string, Host[]][] {
  const groups = new Map<string, Host[]>();
  for (const h of [...hosts].sort((a, b) => a.name.localeCompare(b.name))) groups.set(h.customer, [...(groups.get(h.customer) ?? []), h]);
  return [...groups].sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));
}

export function CommandCenter() {
  const { data: hosts, error } = useLoad<Host[]>("/hosts", 10);
  const { data: actions } = useLoad<Action[]>("/actions");
  const [chosen, setChosen] = useState<number[]>([]);
  const [name, setName] = useState("apps.check");
  const [needed, setNeeded] = useState(false);
  const [code, setCode] = useState("");
  const [answers, setAnswers] = useState<Answer[]>();
  const ready = hosts?.filter((h) => h.control && h.status === "active" && h.online) ?? [];
  const usable = NAMES.map((n) => actions?.find((a) => a.action === n)).filter((a): a is Action => !!a);
  const picked = chosen.filter((id) => ready.some((h) => h.id === id));
  const toggle = (ids: number[], on: boolean) => setChosen((c) => (on ? [...new Set([...c, ...ids])] : c.filter((x) => !ids.includes(x))));
  const run = async () => {
    if (needed) { await api("POST", "/auth/fresh-code", { code }); setNeeded(false); setCode(""); }
    try { setAnswers(await api<Answer[]>("POST", "/operations", { action: name, host_ids: picked })); }
    catch (e) { if (e instanceof ApiError && e.code === "code_needed") setNeeded(true); else throw e; }
  };
  if (answers) return <Results answers={answers} hosts={hosts ?? []} back={() => setAnswers(undefined)} />;
  return (
    <>
      <h1>Command center</h1>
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
          {needed && <Field label="New code from your authenticator app" value={code} onChange={(e) => setCode(e.target.value)}
            inputMode="numeric" autoComplete="one-time-code" autoFocus required />}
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
      <h1>{label ?? "Nothing was started"}</h1>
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
