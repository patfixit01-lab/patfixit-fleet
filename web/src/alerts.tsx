import { useEffect, useState } from "react";
import { api } from "./api";
import { adminApi } from "./fresh";
import { Field, Form, message, Notice, useLoad } from "./ui";

interface Channels { telegram: boolean; telegram_chat: string; ntfy_url: string; ntfy_token: boolean }

export function Alerts() {
  const { data, error, reload } = useLoad<Channels>("/alert-channels");
  const [token, setToken] = useState("");
  const [chat, setChat] = useState("");
  const [url, setUrl] = useState("");
  const [ntfy, setNtfy] = useState("");
  const [told, setTold] = useState<{ kind: "good" | "bad"; text: string }>();
  useEffect(() => { if (data) { setChat(data.telegram_chat); setUrl(data.ntfy_url); } }, [data]);
  const save = async (body: object) => {
    setTold(undefined);
    await adminApi("PATCH", "/alert-channels", body);
    setToken(""); setNtfy(""); setTold({ kind: "good", text: "Saved." }); await reload();
  };
  const off = async (body: object) => { try { await save(body); } catch (e) { setTold({ kind: "bad", text: message(e) }); } };
  const test = async () => {
    try { await api("POST", "/alert-channels/test"); setTold({ kind: "good", text: "Sent. It should arrive in a few seconds." }); }
    catch (e) { setTold({ kind: "bad", text: message(e) }); }
  };
  const on = data && (data.ntfy_url || (data.telegram && data.telegram_chat));
  return (
    <>
      <h2>Alerts</h2>
      <p>You get a message when a problem lasts longer than 2 minutes, and one when it is over: a server is offline, a disk is full, a container is unhealthy.</p>
      <Notice>{error}</Notice>
      <Notice kind={told?.kind}>{told?.text}</Notice>
      {data && !on && <p>No alerts are sent yet. Set up at least one of these.</p>}
      {on && <button onClick={test}>Send a test</button>}
      <div className="columns">
        <section>
          <h3>Telegram</h3>
          <Form submit="Save Telegram" action={() => save({ telegram_chat: chat, ...(token ? { telegram_token: token } : {}) })}>
            <Field label="Bot token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)}
              hint={data?.telegram ? "Saved. Type a new one to replace it." : "Make a bot with @BotFather in Telegram."} />
            <Field label="Chat number" value={chat} onChange={(e) => setChat(e.target.value)} hint="Write to your bot first. @userinfobot shows your number." />
          </Form>
          {data?.telegram && <button className="link" onClick={() => off({ telegram_token: "", telegram_chat: "" })}>Switch Telegram off</button>}
        </section>
        <section>
          <h3>ntfy</h3>
          <Form submit="Save ntfy" action={() => save({ ntfy_url: url, ...(ntfy ? { ntfy_token: ntfy } : {}) })}>
            <Field label="Address with topic" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://ntfy.sh/a-long-secret-topic"
              hint="Anyone who knows a public topic can read it." />
            <Field label="Access token" type="password" autoComplete="off" value={ntfy} onChange={(e) => setNtfy(e.target.value)}
              hint={data?.ntfy_token ? "Saved. Type a new one to replace it." : "Only if your ntfy server needs one."} />
          </Form>
          {data?.ntfy_url && <button className="link" onClick={() => off({ ntfy_url: "", ntfy_token: "" })}>Switch ntfy off</button>}
        </section>
      </div>
    </>
  );
}
