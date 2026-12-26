import { useState } from "react";
import { api, ApiError, type Token } from "./api";
import { Field, Form, message, Notice, useLoad, when } from "./ui";

export function Tokens() {
  const { data, error, reload } = useLoad<Token[]>("/tokens");
  const [name, setName] = useState("");
  const [scope, setScope] = useState("read");
  const [days, setDays] = useState("90");
  const [needed, setNeeded] = useState(false);
  const [code, setCode] = useState("");
  const [fresh, setFresh] = useState("");
  const [bad, setBad] = useState("");
  const make = async () => {
    if (needed) { await api("POST", "/auth/fresh-code", { code }); setNeeded(false); setCode(""); }
    try {
      const r = await api<{ token: string }>("POST", "/tokens", { name, scope, days: Number(days) });
      setFresh(r.token); setName(""); await reload();
    } catch (e) { if (e instanceof ApiError && e.code === "code_needed") setNeeded(true); else throw e; }
  };
  const end = async (id: number) => { try { await api("DELETE", `/tokens/${id}`); setBad(""); } catch (e) { setBad(message(e)); } await reload(); };
  return (
    <>
      <h2>API tokens</h2>
      <p>For your own scripts and other programs. A token stops working when its admin loses that role.</p>
      <Notice>{error || bad}</Notice>
      <ul className="list">{data?.map((t) => (
        <li key={t.id}><div className="grow"><strong>{t.name}</strong>
          <small>{t.scope === "control" ? "Can control" : "Can look"}, until {when(t.expires_at)}, {t.used_at ? `used ${when(t.used_at)}` : "never used"}</small></div>
          <button aria-label={`Delete token ${t.name}`} onClick={() => end(t.id)}>Delete</button></li>
      ))}</ul>
      {fresh && (
        <div className="notice good">
          <p><strong>Copy it now. It is shown only once.</strong></p>
          <pre>{fresh}</pre>
          <p>Try it on a computer that has Fleet's certificate file:</p>
          <pre>{`curl --cacert fleet-ca.crt -H "Authorization: Bearer ${fresh}" ${location.origin}/api/v1/hosts`}</pre>
          <button onClick={() => setFresh("")}>I copied it</button>
        </div>
      )}
      <Form action={make} submit="Make a token">
        <Field label="What is it for?" value={name} onChange={(e) => setName(e.target.value)} maxLength={40} required />
        <label className="field"><span>It can</span>
          <select value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="read">Look only</option>
            <option value="control">Look, start, restart, back up and check</option>
          </select>
          <small>Stopping, installing, updating, restarting a server and switching it off always need a person.</small></label>
        <Field label="Days until it ends" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} required />
        {needed && <Field label="New code from your authenticator app" value={code} onChange={(e) => setCode(e.target.value)}
          inputMode="numeric" autoComplete="one-time-code" required />}
      </Form>
    </>
  );
}
