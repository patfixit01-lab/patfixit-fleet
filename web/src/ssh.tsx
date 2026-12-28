import { useEffect, useState } from "react";
import type { HostDetails } from "./api";
import { adminApi } from "./fresh";
import { Copy } from "./servers";
import { Field, Form, Notice, useLoad } from "./ui";

/** Fleet opens no shell itself: whoever took it over would have one on every server. Termix has its own login and keys. */
export function SshButton({ host, admin }: { host: HostDetails; admin: boolean }) {
  const [open, setOpen] = useState(false);
  const [user, setUser] = useState("");
  const { termix, desktop, port } = host.ssh;
  const name = user.trim(), fine = /^[A-Za-z0-9_][A-Za-z0-9._@-]*$/.test(name);
  const at = host.address.includes(":") ? `[${host.address}]` : host.address;  // IPv6
  const command = `ssh ${port === 22 ? "" : `-p ${port} `}${fine ? `${name}@` : ""}${host.address}`;
  return (
    <>
      <button aria-expanded={open} onClick={() => setOpen(!open)}>SSH</button>
      {open && (
        <section className="wide" aria-label={`SSH to ${host.name}`}>
          {termix ? <p><a className="button primary" href={termix} target="_blank" rel="noreferrer">Open Termix</a></p>
            : <p>{admin ? <>For a terminal in the browser, install Termix under <a href="#command/install">Install apps</a> and open it to the network. Fleet finds it by itself. You can also enter an address under <a href="#account">Settings</a>.</> : "An admin can add Termix, for a terminal in the browser."}</p>}
          {desktop && <p><a className="button" href={desktop} target="_blank" rel="noreferrer">Open remote desktop (Guacamole)</a></p>}
          <Field label="Your user on this server" value={user} onChange={(e) => setUser(e.target.value)} maxLength={64} autoCapitalize="none" autoComplete="off"
            hint="Your own user, not Fleet's. Fleet doesn't store it." />
          <pre>{command}</pre>
          <div className="row"><Copy key={command} text={command} />
            {fine && <a className="button" href={`ssh://${encodeURIComponent(name)}@${at}:${port}`}>Open in a terminal app</a>}</div>
        </section>
      )}
    </>
  );
}

export function TermixAddress() {
  const { data, error, reload } = useLoad<{ termix: string }>("/settings");
  const [address, setAddress] = useState<string>();
  const [done, setDone] = useState("");
  useEffect(() => { if (data && address === undefined) setAddress(data.termix); }, [data, address]);
  return (
    <>
      <h2>Terminal</h2>
      <Notice>{error}</Notice>
      <Form submit="Save" action={async () => { setDone(""); await adminApi("PATCH", "/settings", { termix: address ?? "" }); await reload(); setDone("Saved."); }}>
        <Field label="Address of Termix" value={address ?? ""} onChange={(e) => setAddress(e.target.value)} maxLength={200} inputMode="url" autoCapitalize="none" placeholder="https://..."
          hint="The SSH button of each server opens it. Empty: Fleet uses the Termix that it finds on your servers." />
        <Notice kind="good">{done}</Notice>
      </Form>
    </>
  );
}
