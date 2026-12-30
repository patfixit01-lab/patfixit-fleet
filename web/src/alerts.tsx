import { useEffect, useState } from "react";
import { api, type Delivery } from "./api";
import { adminApi } from "./fresh";
import { ago, Field, Form, message, Notice, useLoad } from "./ui";

interface Channels {
  telegram: boolean; telegram_chat: string; telegram_commands: boolean; telegram_problem: string; ntfy_url: string; ntfy_token: boolean; ping: boolean;
  delivery: Delivery[];
}

export function Alerts() {
  const { data, error, reload } = useLoad<Channels>("/alert-channels");
  const [token, setToken] = useState("");
  const [chat, setChat] = useState("");
  const [commands, setCommands] = useState(false);
  const [url, setUrl] = useState("");
  const [ntfy, setNtfy] = useState("");
  const [ping, setPing] = useState("");
  const [told, setTold] = useState<{ kind: "good" | "bad"; text: string }>();
  useEffect(() => { if (data) { setChat(data.telegram_chat); setCommands(data.telegram_commands); setUrl(data.ntfy_url); } }, [data]);
  const save = async (body: object) => {
    setTold(undefined);
    await adminApi("PATCH", "/alert-channels", body);
    setToken(""); setNtfy(""); setPing(""); setTold({ kind: "good", text: "Saved." }); await reload();
  };
  const off = async (body: object) => { try { await save(body); } catch (e) { setTold({ kind: "bad", text: message(e) }); } };
  const test = async () => {
    try { await api("POST", "/alert-channels/test"); setTold({ kind: "good", text: "Sent. It should arrive in a few seconds." }); }
    catch (e) { setTold({ kind: "bad", text: message(e) }); }
    await reload();
  };
  const on = data && (data.ntfy_url || data.ping || (data.telegram && data.telegram_chat));
  const alerts = data && (data.ntfy_url || (data.telegram && data.telegram_chat));
  return (
    <>
      <h2>Alerts</h2>
      <p>You get a message when a problem lasts longer than 2 minutes, and one when it is over: a server is offline, a disk is full, a container is unhealthy.</p>
      <Notice>{error}</Notice>
      <Notice kind={told?.kind}>{told?.text}</Notice>
      {data?.delivery.map((x) => <Notice key={x.channel}>{`${x.channel} is not getting your alerts: ${x.problem}, first ${ago(x.since)}.`}</Notice>)}
      {data && !alerts && <p>No alerts are sent yet. Set up Telegram or ntfy.</p>}
      {on && <button onClick={test}>Send a test</button>}
      <div className="columns">
        <section>
          <h3>Telegram</h3>
          <Form submit="Save Telegram" action={() => save({ telegram_chat: chat, telegram_commands: commands, ...(token ? { telegram_token: token } : {}) })}>
            <Field label="Bot token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)}
              hint={data?.telegram ? "Saved. Type a new one to replace it." : "Make a bot with @BotFather in Telegram."} />
            <Field label="Chat number" value={chat} onChange={(e) => setChat(e.target.value)} hint="Write to your bot first. @userinfobot shows your number." />
            <label className="check"><input type="checkbox" checked={commands} onChange={(e) => setCommands(e.target.checked)} />
              <span>Answer my questions<small>Write /status, /problems or /containers to your bot. Only this chat number gets an answer, and nothing can be changed from there.</small></span></label>
          </Form>
          {data?.telegram_problem && <Notice>{data.telegram_problem}</Notice>}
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
        <section>
          <h3>When Fleet is down</h3>
          <Form submit="Save ping" action={() => save(ping ? { ping_url: ping } : {})}>
            <Field label="Push address of your monitor" type="password" autoComplete="off" value={ping} onChange={(e) => setPing(e.target.value)}
              hint={data?.ping ? "Saved. Type a new one to replace it." : "In Uptime Kuma, add a monitor of the type Push and copy its address. Fleet calls it every minute."} />
          </Form>
          {data?.ping && <button className="link" onClick={() => off({ ping_url: "" })}>Switch the ping off</button>}
        </section>
      </div>
    </>
  );
}
