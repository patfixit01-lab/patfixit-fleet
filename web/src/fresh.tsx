import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { Field, message, Notice } from "./ui";

/** Risky actions need a new one-time code. Asks for it only when the server wants one, then tries again. */
export function useFreshCode(): { field: ReactNode; guard: (run: () => Promise<void>) => Promise<void> } {
  const [needed, setNeeded] = useState(false);
  const [code, setCode] = useState("");
  const guard = useCallback(async (run: () => Promise<void>) => {
    if (needed) { await api("POST", "/auth/fresh-code", { code }); setNeeded(false); setCode(""); }
    try { await run(); } catch (e) { if (e instanceof ApiError && e.code === "code_needed") setNeeded(true); else throw e; }
  }, [needed, code]);
  const field = needed && <Field label="New code from your authenticator app" value={code} onChange={(e) => setCode(e.target.value)}
    hint="Risky actions need a code from the last 5 minutes." inputMode="numeric" autoComplete="one-time-code" autoFocus required />;
  return { field, guard };
}

interface Waiting { done: () => void; stop: (e: ApiError) => void }
let ask: (w: Waiting) => void = (w) => w.stop(new ApiError(403, "code_needed", "Type a new code from your authenticator app."));

/** For single buttons of admins. When the server wants a new code, one question for the whole page asks for it. */
export async function adminApi<T>(method: string, path: string, body?: unknown): Promise<T> {
  try { return await api<T>(method, path, body); } catch (e) {
    if (!(e instanceof ApiError && e.code === "code_needed")) throw e;
    await new Promise<void>((done, stop) => ask({ done, stop }));
    return api<T>(method, path, body);
  }
}

/** The question that adminApi asks. It is on the page once. */
export function CodeQuestion() {
  const box = useRef<HTMLDialogElement>(null);
  const waiting = useRef<Waiting[]>([]);
  const [code, setCode] = useState("");
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { ask = (w) => { waiting.current.push(w); setCode(""); setBad(""); if (!box.current?.open) box.current?.showModal(); }; }, []);
  const go = async () => {
    if (busy) return;
    setBusy(true); setBad("");
    try {
      await api("POST", "/auth/fresh-code", { code });
      waiting.current.splice(0).forEach((w) => w.done());
      box.current?.close();
    } catch (e) { setBad(message(e)); }
    setBusy(false);
  };
  const closed = () => waiting.current.splice(0).forEach((w) => w.stop(new ApiError(403, "code_needed", "Nothing was changed.")));
  return (
    <dialog ref={box} onClose={closed} aria-labelledby="code-question">
      <form method="dialog" onSubmit={(e) => { e.preventDefault(); void go(); }}>
        <h2 id="code-question">Is it you?</h2>
        <Field label="New code from your authenticator app" value={code} onChange={(e) => setCode(e.target.value)}
          hint="This change needs a code from the last 5 minutes." inputMode="numeric" autoComplete="one-time-code" autoFocus required />
        <Notice>{bad}</Notice>
        <div className="row">
          <button type="button" onClick={() => box.current?.close()}>Cancel</button>
          <button className="primary" disabled={busy}>{busy ? "Please wait" : "Confirm"}</button>
        </div>
      </form>
    </dialog>
  );
}
