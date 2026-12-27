import { useState } from "react";
import { api, type Customer } from "./api";

export interface Seen { all_customers: boolean; customers: number[] }

/** Which servers this user sees. Saves each click, because a user must never see more than the page says. */
export function Sees({ user, all, chosen, customers, save }: { user: string; all: boolean; chosen: number[]; customers: Customer[]; save: (s: Seen) => void }) {
  const names = customers.filter((c) => chosen.includes(c.id)).map((c) => c.name);
  return (
    <details className="sees">
      <summary>Sees: {all ? "all servers" : names.join(", ") || "nothing yet"}</summary>
      <fieldset>
        <legend>{user} sees</legend>
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => save({ all_customers: e.target.checked, customers: chosen })} />
          All servers and devices, also new ones</label>
        {!all && customers.map((c) => (
          <label className="check" key={c.id}><input type="checkbox" checked={chosen.includes(c.id)}
            onChange={(e) => save({ all_customers: false, customers: e.target.checked ? [...chosen, c.id] : chosen.filter((n) => n !== c.id) })} />
            {c.name}</label>
        ))}
        {!all && !customers.length && <p>There are no customers yet. Open a server and fill in <strong>Customer</strong>.</p>}
      </fieldset>
    </details>
  );
}

export function Customers({ customers, run }: { customers: Customer[]; run: (f: () => Promise<unknown>) => Promise<void> }) {
  if (!customers.length) return null;
  return (
    <>
      <h2>Customers</h2>
      <p>You choose the customer of a server on its page.</p>
      <ul className="list">{customers.map((c) => <Row key={`${c.id} ${c.name}`} c={c} run={run} />)}</ul>
    </>
  );
}

function Row({ c, run }: { c: Customer; run: (f: () => Promise<unknown>) => Promise<void> }) {
  const [name, setName] = useState<string>();
  return (
    <li>
      <div className="grow">{name === undefined ? <strong>{c.name}</strong>
        : <input aria-label={`New name of ${c.name}`} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} autoFocus />}
        <small>{c.servers} {c.servers === 1 ? "server" : "servers"}</small></div>
      {name === undefined ? <button onClick={() => setName(c.name)}>Rename</button>
        : <><button className="primary" onClick={() => run(async () => { await api("PATCH", `/customers/${c.id}`, { name }); setName(undefined); })}>Save</button>
            <button onClick={() => setName(undefined)}>Cancel</button></>}
      {c.servers === 0 && name === undefined && <button onClick={() => run(() => api("DELETE", `/customers/${c.id}`))}>Remove</button>}
    </li>
  );
}
