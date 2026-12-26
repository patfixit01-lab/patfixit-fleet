import { useEffect, useState } from "react";
import { api, type Me } from "./api";
import { Field, Form, message, Notice } from "./ui";

const nameField = { autoComplete: "username", autoCapitalize: "none", spellCheck: false, required: true, maxLength: 32 };

function useAccount() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const check = () => { if (password !== again) throw new Mismatch(); };
  const fields = (
    <>
      <Field label="User name" {...nameField} value={username} onChange={(e) => setUsername(e.target.value)} />
      <Field label="Password" hint="At least 12 characters" type="password" autoComplete="new-password" minLength={12}
        required value={password} onChange={(e) => setPassword(e.target.value)} />
      <Field label="Password again" type="password" autoComplete="new-password" required value={again}
        onChange={(e) => setAgain(e.target.value)} />
    </>
  );
  return { username, password, check, fields };
}
class Mismatch extends Error {}
const same = async (check: () => void, go: () => Promise<void>, say: (s: string) => void) => {
  say("");
  try { check(); } catch { say("The two passwords are different."); return; }
  await go();
};

export function Setup({ done }: { done: () => void }) {
  const a = useAccount();
  const [code, setCode] = useState("");
  const [bad, setBad] = useState("");
  return (
    <>
      <h1>Set up Fleet</h1>
      <p>Make the first admin account. The installer showed the setup code on the server.</p>
      <Form submit="Create admin" action={() => same(a.check, async () => {
        await api("POST", "/setup", { username: a.username, password: a.password, setup_code: code }); done();
      }, setBad)}>
        <Field label="Setup code" className="code" autoComplete="off" autoCapitalize="characters" required value={code}
          onChange={(e) => setCode(e.target.value)} />
        {a.fields}
        <Notice>{bad}</Notice>
      </Form>
      <details><summary>I don't have a code</summary><p>Run this on the server:</p><pre>sudo ./install.sh setup-code</pre></details>
    </>
  );
}

export function Register({ back }: { back: () => void }) {
  const a = useAccount();
  const [sent, setSent] = useState("");
  const [bad, setBad] = useState("");
  if (sent) return <><h1>Request sent</h1><p>{sent}</p><button onClick={back}>Back to login</button></>;
  return (
    <>
      <h1>Request an account</h1>
      <p>An admin has to approve it before you can log in.</p>
      <Form submit="Send request" action={() => same(a.check, async () => {
        setSent((await api<{ message: string }>("POST", "/register", { username: a.username, password: a.password })).message);
      }, setBad)}>
        {a.fields}
        <Notice>{bad}</Notice>
      </Form>
      <button className="link" onClick={back}>Back to login</button>
    </>
  );
}

export function Login({ signup, register, next }: { signup: boolean; register: () => void; next: (m: Me) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  return (
    <>
      <h1>Log in</h1>
      <Form submit="Continue" action={async () => next(await api<Me>("POST", "/auth/login", { username, password }))}>
        <Field label="User name" {...nameField} value={username} onChange={(e) => setUsername(e.target.value)} />
        <Field label="Password" type="password" autoComplete="current-password" required value={password}
          onChange={(e) => setPassword(e.target.value)} />
      </Form>
      {signup && <button className="link" onClick={register}>Request an account</button>}
    </>
  );
}

interface Enrolled { secret: string; uri: string; qr: string }
type Done = Me & { recovery_codes?: string[] };

export function OneTimeCode({ me, next, cancel }: { me: Me; next: (m: Me) => void; cancel: () => void }) {
  const [enrolled, setEnrolled] = useState<Enrolled>();
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(false);
  const [finished, setFinished] = useState<Done>();
  const [bad, setBad] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (me.code_ready) return;
    let current = true;
    api<Enrolled>("POST", "/auth/totp/enroll").then((e) => { if (current) setEnrolled(e); }).catch((e) => setBad(message(e)));
    return () => { current = false; };
  }, [me.code_ready]);

  if (finished?.recovery_codes) return (
    <>
      <h1>Save your recovery codes</h1>
      <p>Each code logs you in once when you don't have your phone. <strong>They are shown only now.</strong> Keep them in a
        password manager or on paper.</p>
      <ul className="codes">{finished.recovery_codes.map((c) => <li key={c}>{c}</li>)}</ul>
      <label className="check"><input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
        I saved these codes</label>
      <button className="primary" disabled={!saved} onClick={() => next(finished)}>Open Fleet</button>
    </>
  );
  const verify = async () => {
    const r = await api<Done>("POST", recovery ? "/auth/recovery" : "/auth/totp/verify", { code });
    if (r.recovery_codes?.length) setFinished(r); else next(r);
  };
  return (
    <>
      <h1>{me.code_ready ? "One-time code" : "Set up your authenticator"}</h1>
      <Notice>{bad}</Notice>
      {!me.code_ready && enrolled && (
        <>
          <p>Scan this with Apple Passwords, Google Authenticator or a similar app. Then type the code it shows.</p>
          <img className="qr" src={enrolled.qr} alt="QR code for your authenticator app" />
          <p className="actions"><a href={enrolled.uri}>Open in an app on this phone</a></p>
          <details><summary>Type it in by hand</summary><pre>{enrolled.secret.match(/.{1,4}/g)?.join(" ")}</pre></details>
        </>
      )}
      <Form submit="Log in" action={verify}>
        {recovery
          ? <Field key="r" label="Recovery code" className="code" autoComplete="off" autoCapitalize="characters" required
              value={code} onChange={(e) => setCode(e.target.value)} />
          : <Field key="c" label="Code from your app" className="code" inputMode="numeric" autoComplete="one-time-code"
              pattern="[0-9 ]{6,7}" title="6 digits" required value={code} onChange={(e) => setCode(e.target.value)} />}
      </Form>
      {me.code_ready && <button className="link" onClick={() => { setRecovery(!recovery); setCode(""); }}>
        {recovery ? "Use my authenticator app" : "I don't have my phone"}</button>}
      <button className="link" onClick={cancel}>Use another account</button>
    </>
  );
}
