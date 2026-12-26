import { type ReactNode, useCallback, useState } from "react";
import { api, ApiError } from "./api";
import { Field } from "./ui";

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
