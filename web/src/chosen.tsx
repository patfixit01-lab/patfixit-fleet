/** Several apps chosen in the list of everything: one question for all of them, and how each one went. */
import { useEffect, useRef, useState } from "react";
import { type Action, type Answered, api, type Operation, type Running } from "./api";
import { Notes, Status } from "./control";
import { useFreshCode } from "./fresh";
import { message, Notice, useLoad } from "./ui";

type Can = (name: string) => Action | undefined;
export const keyOf = (r: Running) => `${r.host_id} ${r.kind} ${r.name}`;
export const canBeChosen = (r: Running, can: Can) => r.kind === "container" && r.control && r.online && r.project !== "patfixit-fleet" && !!can("container.start");

const up = (r: Running) => r.state === "running" || r.state === "restarting";
const WORDS: [string, (r: Running) => string][] = [  // the name that the action needs, or nothing when it doesn't fit
  ["container.restart", (r) => (up(r) ? r.name : "")],
  ["container.start", (r) => (up(r) ? "" : r.name)],
  ["container.stop", (r) => (up(r) ? r.name : "")],
  ["app.update", (r) => (r.platform === "windows" ? "" : r.app)],
];

export function ChosenBar({ rows, can, clear, all }: { rows: Running[]; can: Can; clear: () => void; all: () => void }) {
  const [asked, setAsked] = useState<{ action: Action; name: (r: Running) => string }>();
  const [answers, setAnswers] = useState<Answered[]>();
  if (answers) return <Went answers={answers} hosts={new Map(rows.map((r) => [r.host_id, r.host]))} close={() => { setAnswers(undefined); clear(); }} />;
  return (
    <section className="chosen" aria-label="Chosen apps">
      <strong>{rows.length} chosen</strong>
      {WORDS.map(([word, name]) => {
        const action = can(word), n = rows.filter(name).length;
        return action && n > 0 && <button key={word} onClick={() => setAsked({ action, name })}>{action.label} {n}</button>;
      })}
      <button className="link" onClick={all}>Choose all shown</button>
      <button className="link" onClick={clear}>Clear</button>
      {asked && <Together rows={rows.filter(asked.name)} {...asked} close={() => setAsked(undefined)} done={(a) => { setAsked(undefined); setAnswers(a); }} />}
    </section>
  );
}

function Together({ rows, action, name, close, done }:
  { rows: Running[]; action: Action; name: (r: Running) => string; close: () => void; done: (a: Answered[]) => void }) {
  const box = useRef<HTMLDialogElement>(null);
  const { field, guard } = useFreshCode();
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!box.current?.open) box.current?.showModal(); }, []);
  const go = async () => {
    if (busy) return;
    setBusy(true); setBad("");
    try {
      await guard(async () => done(await api<Answered[]>("POST", "/operations/list", { action: action.action, items: rows.map((r) => ({ host_id: r.host_id, target: name(r) })) })));
    } catch (e) { setBad(message(e)); }
    setBusy(false);
  };
  return (
    <dialog ref={box} onClose={close} aria-labelledby="together">
      <form method="dialog" onSubmit={(e) => { e.preventDefault(); void go(); }}>
        <h2 id="together">{action.label}: {rows.length} {rows.length === 1 ? "app" : "apps"}</h2>
        <p>{action.effect} One after the other on each server. One that fails doesn't stop the rest.</p>
        <ul className="several">{rows.map((r) => <li key={keyOf(r)}>{name(r)} <small>on {r.host}</small>{action.action === "app.update" && r.notes && <> <Notes link={r.notes} name={r.product || r.app} /></>}</li>)}</ul>
        {rows.length > 200 && <Notice>At most 200 at once. Choose fewer.</Notice>}
        {field}
        <Notice>{bad}</Notice>
        <div className="row">
          <button type="button" onClick={() => box.current?.close()}>Cancel</button>
          <button className="primary" disabled={busy || rows.length > 200}>{busy ? "Please wait" : action.label}</button>
        </div>
      </form>
    </dialog>
  );
}

function Went({ answers, hosts, close }: { answers: Answered[]; hosts: Map<number, string>; close: () => void }) {
  const [names] = useState(hosts);  // the list behind it can change
  const batch = answers.map((a) => ("batch" in a ? a.batch : "")).find(Boolean);
  const { data, error } = useLoad<Operation[]>(`/operations?batch=${batch ?? "none"}`, 2);
  const now = answers.map((a) => ("id" in a ? data?.find((o) => o.id === a.id) ?? a : a));
  const over = now.every((a) => "error" in a || !["queued", "running"].includes(a.status));
  return (
    <section className="chosen went" aria-label="Chosen apps">
      <div className="row" role="status"><strong>{now.filter((a) => "status" in a && a.status === "succeeded").length} of {now.length} done</strong>
        <button onClick={close}>{over ? "Close" : "Hide"}</button></div>
      <Notice>{error}</Notice>
      <ul className="list">{now.map((a) => (
        <li key={`${a.host_id} ${a.target}`}><div className="grow"><strong>{a.target}</strong><small>{"host" in a ? a.host : names.get(a.host_id)}{"error" in a ? `. ${a.error}` : a.note && a.note !== "Done" && `. ${a.note}`}</small></div>
          {"error" in a ? <span className="state bad">Not started</span> : <><Status op={a} /><a className="button" href={`#activity/${a.id}`} aria-label={`Output of ${a.target} on ${a.host}`}>Output</a></>}</li>
      ))}</ul>
    </section>
  );
}
