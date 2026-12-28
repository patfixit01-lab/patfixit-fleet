import { type FormEvent, type InputHTMLAttributes, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

export const message = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong in this page. Reload it.");

/** Loads now, and again every few seconds while the page is visible. */
export function useLoad<T>(path: string, seconds = 0) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const last = useRef(0), open = useRef(0);
  const reload = useCallback(async (background = false) => {
    if (background && open.current) return;  // a slow server gets time to answer, instead of the same question again
    open.current++;
    const mine = ++last.current;  // an older answer that arrives late must not replace a newer one
    try {
      const next = await api<T>("GET", path, undefined, background);
      if (mine === last.current) { setData(next); setError(""); }
    } catch (e) { if (mine === last.current) setError(message(e)); }
    finally { open.current--; }
  }, [path]);
  useEffect(() => {
    void reload();
    if (!seconds) return;
    const refresh = () => { if (!document.hidden) void reload(true); };
    const timer = setInterval(refresh, seconds * 1000);
    document.addEventListener("visibilitychange", refresh);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", refresh); };
  }, [reload, seconds]);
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
export function Form({ action, submit, children, disabled }: { action: () => Promise<void>; submit: string; children: ReactNode; disabled?: boolean }) {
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
      <button className="primary" disabled={busy || disabled}>{busy ? "Please wait" : submit}</button>
    </form>
  );
}

export const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function size(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let i = 0;
  while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i++; }
  return `${bytes >= 100 || i === 0 ? Math.round(bytes) : bytes.toFixed(1)} ${units[i]}`;
}

export function duration(seconds: number): string {
  const d = Math.floor(seconds / 86400), h = Math.floor((seconds % 86400) / 3600), m = Math.floor((seconds % 3600) / 60);
  return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min`;
}

export const ago = (iso: string) => `${duration(Math.max(0, (Date.now() - Date.parse(iso)) / 1000))} ago`;
