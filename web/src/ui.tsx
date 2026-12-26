import { type FormEvent, type InputHTMLAttributes, type ReactNode, useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";

export const message = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong in this page. Reload it.");

export function useLoad<T>(path: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const reload = useCallback(async () => {
    try { setData(await api<T>("GET", path)); setError(""); } catch (e) { setError(message(e)); }
  }, [path]);
  useEffect(() => { void reload(); }, [reload]);
  return { data, error, reload };
}

export function Field({ label, hint, ...input }: { label: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="field">
      <span>{label}</span>
      <input {...input} />
      {hint && <small>{hint}</small>}
    </label>
  );
}

export function Notice({ children, kind = "bad" }: { children: ReactNode; kind?: "bad" | "good" | "warn" }) {
  return children ? <p className={`notice ${kind}`} role={kind === "bad" ? "alert" : "status"}>{children}</p> : null;
}

/** A form that shows the server's answer and can't be sent twice. */
export function Form({ action, submit, children }: { action: () => Promise<void>; submit: string; children: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true); setError("");
    try { await action(); } catch (x) { setError(message(x)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={send}>
      {children}
      <Notice>{error}</Notice>
      <button className="primary" disabled={busy}>{busy ? "Please wait" : submit}</button>
    </form>
  );
}

export const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
