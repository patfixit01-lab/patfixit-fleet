/** Discovery: what was found, what changed, and what an admin lets Fleet check. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Change, type Discovery, type Health, type Integration, type InventoryItem, type Me } from "./api";
import { adminApi } from "./fresh";
import { ago, Field, Form, message, Notice, useLoad, when } from "./ui";

const TABS = { changes: "Changes", integrations: "Integrations", devices: "Devices", inventory: "Inventory", settings: "Settings" };
type Tab = keyof typeof TABS;
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function useScan(reload: () => Promise<void>) {
  const [busy, setBusy] = useState(false);
  const [bad, setBad] = useState("");
  const on = useRef(true);
  useEffect(() => { on.current = true; return () => { on.current = false; }; }, []);
  const scan = async () => {
    setBusy(true); setBad("");
    try {
      await api("POST", "/discovery/scan");
      for (let i = 0; i < 20 && on.current; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        if (!(await api<Discovery>("GET", "/discovery", undefined, true)).scanning) break;
      }
      await reload();
    } catch (e) { setBad(message(e)); }
    if (on.current) setBusy(false);
  };
  return { busy, bad, scan };
}

/** In the command center. */
export function DiscoveryPanel() {
  const { data, error, reload } = useLoad<Discovery>("/discovery", 15);
  const { busy, bad, scan } = useScan(reload);
  if (!data) return <Notice>{error}</Notice>;
  const troubles = Object.keys(data.errors).length;
  return (
    <section className="console" aria-label="Infrastructure discovery">
      <div className="row"><h2>Infrastructure discovery</h2>
        <small>{!data.policy.enabled ? "Switched off" : data.at ? `Last look ${ago(data.at)}, every ${data.policy.minutes} min` : "The first look comes when a server is connected"}</small></div>
      <Notice>{bad}</Notice>
      <div className="control">
        <button className="primary" disabled={busy} onClick={scan}>{busy ? "Scanning" : "Scan now"}</button>
        <a className="button" href="#discovery/changes">{data.unreviewed ? plural(data.unreviewed, "change") + " to review" : "Changes"}</a>
        <a className="button" href="#discovery/integrations">{data.available ? `${data.available} to approve` : "Integrations"}</a>
        <a className="button" href="#discovery/devices">{plural(data.counts.device ?? 0, "device")}</a>
        {data.unhealthy > 0 && <a className="button danger" href="#discovery/integrations">{plural(data.unhealthy, "check")} failing</a>}
        {troubles > 0 && <a className="button" href="#discovery/changes">{plural(troubles, "server")} not read</a>}
      </div>
    </section>
  );
}

export function DiscoveryPage({ me, detail }: { me: Me; detail: string }) {
  const { data, error, reload } = useLoad<Discovery>("/discovery", 10);
  const { busy, bad, scan } = useScan(reload);
  const tabs = (Object.keys(TABS) as Tab[]).filter((t) => t !== "settings" || me.role === "admin");
  const start = tabs.find((t) => t === detail) ?? "changes";
  const [tab, setTab] = useState<Tab>(start);
  useEffect(() => {
    const f = () => { const t = location.hash.split("/")[1]; if (t && t in TABS) setTab(t as Tab); };
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  const [round, setRound] = useState(0);
  const go = async () => { await scan(); setRound((r) => r + 1); };
  return (
    <>
      <a href="#command">Command center</a>
      <div className="row head"><h1>Infrastructure discovery</h1>
        {me.role !== "viewer" && <button className="primary" disabled={busy} onClick={go}>{busy ? "Scanning" : "Scan now"}</button>}</div>
      <Notice>{error || bad}</Notice>
      <nav className="tabs" aria-label="Discovery">{tabs.map((t) => <a key={t} href={`#discovery/${t}`} aria-current={t === tab ? "page" : undefined}>{TABS[t]}</a>)}</nav>
      {data && (
        <div key={`${tab} ${round}`}>
          {tab === "changes" && <ChangesTab data={data} me={me} reload={reload} />}
          {tab === "integrations" && <Integrations modules={data.modules} admin={me.role === "admin"} />}
          {tab === "devices" && <Devices admin={me.role === "admin"} />}
          {tab === "inventory" && <Inventory modules={data.modules} />}
          {tab === "settings" && <Settings data={data} reload={reload} />}
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------------- Changes
const TONE: Record<Change["change"], [string, string]> = {
  baseline: ["", "First look"], new: ["good", "New"], back: ["good", "Back"], changed: ["warn", "Changed"], gone: ["bad", "Gone"],
};

export function Changes({ openOnly = false, loaded }: { openOnly?: boolean; loaded?: (newest: number | undefined) => void }) {
  const { data, error } = useLoad<Change[]>(`/discovery/changes${openOnly ? "?open_only=true" : ""}`, 15);
  const [more, setMore] = useState<Change[]>([]);
  const [end, setEnd] = useState(false);
  const [bad, setBad] = useState("");
  useEffect(() => { if (data) loaded?.(data[0]?.id); }, [data, loaded]);
  const all = [...(data ?? []), ...more];
  const older = async () => {
    try {
      const next = await api<Change[]>("GET", `/discovery/changes?before=${all[all.length - 1]!.id}${openOnly ? "&open_only=true" : ""}`);
      setMore([...more, ...next]); setEnd(next.length < 100);
    } catch (e) { setBad(message(e)); }
  };
  return (
    <>
      <Notice>{error || bad}</Notice>
      {data && !all.length && <p>{openOnly ? "Nothing to review." : "No changes yet."}</p>}
      <ul className="list">{all.map((c) => (
        <li key={c.id}>
          <div className="grow"><strong>{c.kind === "device" ? c.detail.split(",")[0] : c.name}</strong>
            <small>{c.what} on {c.host_id ? <a href={`#servers/${c.host_id}`}>{c.host}</a> : c.host}, {when(c.at)}{c.reviewed_by && `, reviewed by ${c.reviewed_by}`}</small>
            {c.detail && <small>{c.kind === "device" ? `${c.name}, ${c.detail}` : c.detail}</small>}</div>
          <span className={`state ${TONE[c.change][0]}`}>{TONE[c.change][1]}</span>
        </li>
      ))}</ul>
      {(data?.length ?? 0) >= 100 && !end && <button className="spaced" onClick={older}>Show older changes</button>}
    </>
  );
}

function ChangesTab({ data, me, reload }: { data: Discovery; me: Me; reload: () => Promise<void> }) {
  const [all, setAll] = useState(false);
  const [newest, setNewest] = useState<number>();
  const [round, setRound] = useState(0);
  const [bad, setBad] = useState("");
  const loaded = useCallback((n: number | undefined) => setNewest(n), []);
  const done = async () => {
    try { await api("POST", "/discovery/changes/reviewed", { up_to: newest }); await reload(); setRound((r) => r + 1); } catch (e) { setBad(message(e)); }
  };
  const errors = Object.entries(data.errors);
  return (
    <>
      <Notice>{bad}</Notice>
      {errors.length > 0 && <div className="notice warn">These could not be read at the last look:<ul>{errors.map(([name, text]) => <li key={name}>{name}: {text}</li>)}</ul></div>}
      <div className="row filter">
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Also reviewed ones</label>
        {me.role !== "viewer" && !all && newest !== undefined && <button onClick={done}>Mark all as reviewed</button>}
      </div>
      <Changes key={`${all} ${round}`} openOnly={!all} loaded={loaded} />
    </>
  );
}

// -------------------------------------------------------------- Integrations
const HEALTH: Record<Health, [string, string]> = { "": ["", ""], new: ["warn", "First check"], ok: ["good", "Answers"], bad: ["bad", "No answer"], gone: ["", "Not there"] };
const STATE: Record<Integration["state"], [string, string]> = { installed: ["good", "Checked"], available: ["warn", "Not checked"], unsupported: ["", "Can't be checked"], ignored: ["", "Set aside"] };

function ModulePicker({ modules, value, onChange }: { modules: string[]; value: string; onChange: (v: string) => void }) {
  return <select aria-label="Module" value={value} onChange={(e) => onChange(e.target.value)}><option value="">All modules</option>{modules.map((m) => <option key={m}>{m}</option>)}</select>;
}

function Integrations({ modules, admin }: { modules: string[]; admin: boolean }) {
  const { data, error, reload } = useLoad<Integration[]>("/integrations", 20);
  const [module, setModule] = useState("");
  const [state, setState] = useState("");
  const [search, setSearch] = useState("");
  const found = (data ?? []).filter((i) => (!module || i.modules.includes(module)) && (!state || i.state === state)
    && `${i.name} ${i.product} ${i.host}`.toLowerCase().includes(search.toLowerCase()));
  const order = { installed: 1, available: 0, unsupported: 2, ignored: 3 };
  found.sort((a, b) => Number(b.health === "bad") - Number(a.health === "bad") || order[a.state] - order[b.state] || a.name.localeCompare(b.name));
  return (
    <>
      <p>Finding an app gives Fleet no right to it. You approve each check here.</p>
      <Notice>{error}</Notice>
      <div className="row filter">
        <input type="search" aria-label="Search integrations" placeholder="App or server" value={search} onChange={(e) => setSearch(e.target.value)} />
        <ModulePicker modules={modules} value={module} onChange={setModule} />
        <select aria-label="State" value={state} onChange={(e) => setState(e.target.value)}><option value="">All states</option>
          {Object.entries(STATE).map(([k, [, t]]) => <option key={k} value={k}>{t}</option>)}</select>
      </div>
      <p className="dim" role="status">{plural(found.length, "app")}</p>
      <ul className="containers">{found.map((i) => <Row key={i.item_id} i={i} admin={admin} reload={reload} />)}</ul>
    </>
  );
}

function Row({ i, admin, reload }: { i: Integration; admin: boolean; reload: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [ask, setAsk] = useState(false);
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (method: string, path: string, body?: object) => {
    setBusy(true); setBad("");
    try { await api(method, path, body); setAsk(false); } catch (e) { setBad(message(e)); }
    await reload(); setBusy(false);
  };
  const shown = i.name.replace(/\.service$/, "");
  const [tone, text] = i.state === "installed" ? HEALTH[i.health] : STATE[i.state];
  return (
    <li>
      <div className="grow"><strong>{i.product || shown}</strong>
        <small>{i.product && i.product !== shown && `${shown}, `}<a href={`#servers/${i.host_id}`}>{i.host}</a>{i.version && `, version ${i.version}`}</small>
        <small>{i.modules.join(", ")}</small></div>
      <span className={`state ${tone}`}>{text}</span>
      <small className="numbers">{i.note || (i.checked_at && `Checked ${ago(i.checked_at)}`)}</small>
      {i.twice && <small className="ports">The same product runs more than once on this server.</small>}
      {i.already && <small className="ports">Something else is checked at this address already.</small>}
      <div className="buttons">
        {admin && i.state === "available" && !i.already && !ask && <button className="primary" aria-label={`Add integration ${shown}`} onClick={() => setAsk(true)}>Add integration</button>}
        {admin && i.state === "available" && <button disabled={busy} aria-label={`Set aside ${shown}`} onClick={() => run("PATCH", `/inventory/${i.item_id}`, { ignored: true })}>Not needed</button>}
        {admin && i.state === "ignored" && <button disabled={busy} onClick={() => run("PATCH", `/inventory/${i.item_id}`, { ignored: false })}>Offer again</button>}
        {admin && i.id && <button disabled={busy} aria-label={`Remove the check of ${shown}`} onClick={() => run("DELETE", `/integrations/${i.id}`)}>Remove check</button>}
        <button aria-expanded={open} aria-label={`About ${shown}`} onClick={() => setOpen(!open)}>{open ? "Hide details" : "Details"}</button>
      </div>
      <div className="wide"><Notice>{bad}</Notice></div>
      {ask && (
        <div className="wide notice warn">
          <p><strong>What Fleet will do:</strong> {i.access}</p>
          <div className="row"><button onClick={() => setAsk(false)}>Cancel</button>
            <button className="primary" disabled={busy} onClick={() => run("POST", "/integrations", { item_id: i.item_id })}>{busy ? "Checking" : "Approve"}</button></div>
        </div>
      )}
      {open && (
        <dl className="wide">
          <dt>Access</dt><dd>{i.access}</dd>
          {i.api && <><dt>API</dt><dd>{i.api}</dd></>}
          {i.approved_at && <><dt>Approved</dt><dd>By {i.approved_by}, {when(i.approved_at)}</dd></>}
          {i.project && <><dt>Compose project</dt><dd>{i.project}</dd></>}
          {i.depends.length > 0 && <><dt>Needs</dt><dd>{i.depends.join(", ")}</dd></>}
          {i.source && <><dt>Source</dt><dd><a href={i.source} target="_blank" rel="noreferrer">{i.source.replace("https://", "")}</a></dd></>}
          {i.advice.map((a) => <div className="pair" key={a.what}><dt>{a.what}</dt><dd><strong>{a.on ? "On. " : "Recommended. "}</strong>{a.text}</dd></div>)}
        </dl>
      )}
    </li>
  );
}

// ------------------------------------------------------------------- Devices
function Devices({ admin }: { admin: boolean }) {
  const { data, error, reload } = useLoad<InventoryItem[]>("/inventory?kind=device", 20);
  return (
    <>
      <p>Other devices that your servers have talked to: storage, printers, switches, phones, or servers that aren't connected yet. Fleet doesn't scan your network for them.</p>
      <Notice>{error}</Notice>
      {data?.length === 0 && <p>None yet.</p>}
      <ul className="containers">{data?.map((d) => <Device key={d.id} d={d} admin={admin} reload={reload} />)}</ul>
    </>
  );
}

function Device({ d, admin, reload }: { d: InventoryItem; admin: boolean; reload: () => Promise<void> }) {
  const [ask, setAsk] = useState(false);
  const [port, setPort] = useState("443");
  const [bad, setBad] = useState("");
  const ip = String(d.data.ip), [tone, text] = HEALTH[d.health];
  const end = async () => { try { await api("DELETE", `/integrations/${d.integration_id}`); setBad(""); } catch (e) { setBad(message(e)); } await reload(); };
  return (
    <li>
      <div className="grow"><strong>{ip}</strong><small>{d.name}, seen by {String(d.data.seen_by)}, since {when(d.first_seen)}</small></div>
      <span className={`state ${tone}`}>{text || "Not checked"}</span>
      <small className="numbers">{d.port && `Port ${d.port}`}{d.note && `, ${d.note}`}</small>
      {admin && (
        <div className="buttons">
          {d.integration_id ? <button aria-label={`Remove the check of ${ip}`} onClick={end}>Remove check</button> : <button aria-label={`Check ${ip}`} aria-expanded={ask} onClick={() => setAsk(!ask)}>Check it</button>}
          {!d.integration_id && <a className="button" href="#servers/add" aria-label={`Add ${ip} as a server`}>Add as server</a>}
        </div>
      )}
      <div className="wide"><Notice>{bad}</Notice></div>
      {ask && !d.integration_id && (
        <div className="wide"><Form submit="Approve" action={async () => { await api("POST", "/integrations", { item_id: d.id, port: Number(port) }); setAsk(false); await reload(); }}>
          <Field label="Port" type="number" min={1} max={65535} required value={port} onChange={(e) => setPort(e.target.value)}
            hint="Fleet connects to this port once a minute. No password, no change. Often 443, 80, 22, or 5001 on a Synology." />
        </Form></div>
      )}
    </li>
  );
}

// ----------------------------------------------------------------- Inventory
function summary(i: InventoryItem): string {
  const d = i.data, list = (x: unknown) => (Array.isArray(x) ? x.join(", ") : "");
  return ({ server: `${d.os}, ${d.kernel}`, container: String(d.image), project: list(d.containers), service: `${d.description || "App"}, port ${list(d.ports)}`,
    interface: `${list(d.addresses) || "No address"}, ${d.mac}`, guest: `${d.name}, ${d.type}`, device: String(d.ip), unit: "Running" } as Record<string, string>)[i.kind] ?? "";
}

function Inventory({ modules }: { modules: string[] }) {
  const { data, error } = useLoad<InventoryItem[]>("/inventory", 30);
  const [module, setModule] = useState("");
  const [kind, setKind] = useState("");
  const [search, setSearch] = useState("");
  const [many, setMany] = useState(false);
  const kinds = [...new Map(data?.map((i) => [i.kind, i.what])).entries()];
  const found = (data ?? []).filter((i) => (!module || i.modules.includes(module)) && (kind ? i.kind === kind : i.kind !== "unit")
    && `${i.name} ${i.host} ${i.product} ${summary(i)}`.toLowerCase().includes(search.toLowerCase()));
  return (
    <>
      <Notice>{error}</Notice>
      <div className="row filter">
        <input type="search" aria-label="Search inventory" placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} />
        <ModulePicker modules={modules} value={module} onChange={setModule} />
        <select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All, without services</option>{kinds.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
      </div>
      <p className="dim" role="status">{plural(found.length, "thing")}</p>
      <ul className="list">{found.slice(0, many ? undefined : 100).map((i) => (
        <li key={i.id}><div className="grow"><strong>{i.name}</strong><small>{i.what}{i.host && ` on ${i.host}`}{i.product && `, ${i.product}`}</small><small>{summary(i)}</small></div>
          {i.gone_at ? <span className="state bad">Gone {ago(i.gone_at)}</span> : <small>Since {when(i.first_seen)}</small>}</li>
      ))}</ul>
      {!many && found.length > 100 && <button className="spaced" onClick={() => setMany(true)}>Show all {found.length}</button>}
    </>
  );
}

// ------------------------------------------------------------------ Settings
function Settings({ data, reload }: { data: Discovery; reload: () => Promise<void> }) {
  const [p, setP] = useState(data.policy);
  const [minutes, setMinutes] = useState(String(data.policy.minutes));
  const [exclude, setExclude] = useState(data.policy.exclude.join("\n"));
  const [done, setDone] = useState("");
  return (
    <Form submit="Save" action={async () => {
      setDone("");
      await adminApi("PATCH", "/discovery", { ...p, minutes: Number(minutes), exclude: exclude.split("\n").map((x) => x.trim()).filter(Boolean) });
      setDone("Saved."); await reload();
    }}>
      <label className="check"><input type="checkbox" checked={p.enabled} onChange={(e) => setP({ ...p, enabled: e.target.checked })} />Look for changes by itself</label>
      <Field label="Minutes between two looks" type="number" min={1} max={1440} required value={minutes} onChange={(e) => setMinutes(e.target.value)}
        hint="It compares what the servers send anyway, so it costs them nothing." />
      <fieldset>
        <legend>When a known app is found</legend>
        <label className="check"><input type="radio" name="onboarding" checked={p.onboarding === "ask"} onChange={() => setP({ ...p, onboarding: "ask" })} />
          <span><strong>Ask me</strong><small>An admin approves each check.</small></span></label>
        <label className="check"><input type="radio" name="onboarding" checked={p.onboarding === "auto"} onChange={() => setP({ ...p, onboarding: "auto" })} />
          <span><strong>Check it by itself</strong><small>Only whether it answers. Nothing with a password, and nothing that changes a server.</small></span></label>
      </fieldset>
      <label className="check"><input type="checkbox" checked={p.notify} onChange={(e) => setP({ ...p, notify: e.target.checked })} />
        <span>Send changes by Telegram and ntfy<small>Not for devices and single services.</small></span></label>
      <label className="field"><span>Leave out</span><textarea rows={4} value={exclude} onChange={(e) => setExclude(e.target.value)} />
        <small>One in each line: the name of a server, container or service, or the address of a device.</small></label>
      <Notice kind="good">{done}</Notice>
    </Form>
  );
}
