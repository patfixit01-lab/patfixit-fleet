import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, ApiError, type Me, whenLoggedOut } from "./api";
import { ActivityPage } from "./control";
import { DiscoveryPage } from "./discovery";
import { CodeQuestion } from "./fresh";
import { Login, OneTimeCode, Register, Setup } from "./login";
import { AccountPage, AuditPage, OverviewPage, UsersPage } from "./pages";
import { ServersPage } from "./servers";
import { CommandCenter } from "./center";
import { message, Notice } from "./ui";
import "./style.css";

type Theme = "dark" | "light";
const savedTheme = (): Theme => { try { return localStorage.getItem("theme") === "light" ? "light" : "dark"; } catch { return "dark"; } };
const PAGES = { overview: "Overview", servers: "Servers", command: "Command center", activity: "Activity", users: "Users", audit: "Audit log", account: "Settings" };
type Page = keyof typeof PAGES;
const UNDER: Record<string, Page> = { discovery: "command" };  // pages that are reached from another one
const pageFromUrl = (): Page => { const p = location.hash.slice(1).split("/")[0]!; return p in PAGES ? (p as Page) : UNDER[p] ?? "overview"; };
const subFromUrl = () => { const p = location.hash.slice(1).split("/")[0]!; return p in UNDER ? p : ""; };
const detailFromUrl = () => location.hash.split("/").slice(1).join("/");

function App() {
  const [state, setState] = useState<{ setup_needed: boolean; signup: boolean }>();
  const [me, setMe] = useState<Me>();
  const [registering, setRegistering] = useState(false);
  const [error, setError] = useState("");
  const [page, setPage] = useState<Page>(pageFromUrl);
  const [detail, setDetail] = useState(detailFromUrl);
  const [sub, setSub] = useState(subFromUrl);
  const [theme, setTheme] = useState<Theme>(savedTheme);

  const load = useCallback(async () => {
    try {
      setState(await api("GET", "/state"));
      try { setMe(await api<Me>("GET", "/me")); } catch (e) { if (!(e instanceof ApiError && e.status === 401)) throw e; }
      setError("");
    } catch (e) { setError(message(e)); }
  }, []);
  useEffect(() => { whenLoggedOut(() => setMe(undefined)); void load(); }, [load]);
  useEffect(() => {
    const f = () => { setPage(pageFromUrl()); setDetail(detailFromUrl()); setSub(subFromUrl()); if (location.hash.slice(1).split("/")[0] !== "command") scrollTo(0, 0); };
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("theme", theme); } catch { /* private mode: the choice lasts until the page closes */ }
  }, [theme]);

  const logout = async () => { try { await api("POST", "/auth/logout"); } catch { /* ended already */ } setMe(undefined); await load(); };

  if (error) return <main className="gate"><Notice>{error}</Notice><button onClick={load}>Try again</button></main>;
  if (!state) return <main className="gate"><p role="status">Loading</p></main>;
  if (me?.stage !== "full") return (
    <main className="gate">
      <p className="brand"><img src="/icon.svg" alt="" />PatFixIt Fleet</p>
      {me ? <OneTimeCode me={me} next={setMe} cancel={logout} />
        : state.setup_needed ? <Setup done={load} />
        : registering ? <Register back={() => setRegistering(false)} />
        : <Login signup={state.signup} register={() => setRegistering(true)} next={setMe} />}
    </main>
  );

  const pages = (Object.keys(PAGES) as Page[]).filter((p) => me.role === "admin" || (p !== "users" && p !== "audit" && !(p === "command" && me.role === "viewer")));
  const shown = pages.includes(page) ? page : "overview";
  return (
    <div className="app">
      <header>
        <p className="brand"><img src="/icon.svg" alt="" />PatFixIt Fleet</p>
        <nav aria-label="Main">{pages.map((p) => <a key={p} href={`#${p}`} aria-current={p === shown ? "page" : undefined}>{PAGES[p]}</a>)}</nav>
        <button className="link" onClick={logout}>Log out</button>
      </header>
      <main key={sub ? sub : shown === "command" ? shown : shown + detail}>
        {shown === "overview" && <OverviewPage me={me} />}
        {shown === "servers" && <ServersPage me={me} detail={detail} />}
        {shown === "command" && sub === "discovery" && <DiscoveryPage me={me} detail={detail} />}
        {shown === "command" && !sub && <CommandCenter me={me} detail={detail} />}
        {shown === "activity" && <ActivityPage detail={detail} />}
        {shown === "users" && <UsersPage />}
        {shown === "audit" && <AuditPage />}
        {shown === "account" && <AccountPage me={me} theme={
          <label className="check"><input type="checkbox" checked={theme === "light"}
            onChange={(e) => setTheme(e.target.checked ? "light" : "dark")} />Light colors</label>} />}
      </main>
      <CodeQuestion />
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
