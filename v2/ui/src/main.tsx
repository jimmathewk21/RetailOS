import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ChangePassword, Login, ManageUsers } from "./accounts";
import { api, roleName } from "./api";
import type { Identity } from "./api";
import "./workspace.css";

type Connection =
  | { state: "checking" }
  | { state: "ready"; schema: number; checked: Date }
  | { state: "unavailable" };

function Status() {
  const [connection, setConnection] = useState<Connection>({ state: "checking" });
  const check = useCallback(async () => {
    setConnection({ state: "checking" });
    try {
      const response = await fetch("/api/ready", { cache: "no-store", signal: AbortSignal.timeout(5000) });
      if (!response.ok) throw new Error("Unavailable");
      const result = await response.json();
      if (result?.status !== "ready" || !Number.isInteger(result.schema_version)) {
        throw new Error("Unexpected readiness response");
      }
      setConnection({ state: "ready", schema: result.schema_version, checked: new Date() });
    } catch {
      setConnection({ state: "unavailable" });
    }
  }, []);

  useEffect(() => { void check(); }, [check]);
  return <>
      <h1>Workspace status</h1>
      <article>
        <div role="status" aria-live="polite">
          <h2>{connection.state === "ready" ? "Workspace ready" :
            connection.state === "checking" ? "Checking local storage…" : "Workspace unavailable"}</h2>
          {connection.state === "ready" && <>
            <dl>
              <div><dt>Operational database</dt><dd>SQLite · schema {connection.schema}</dd></div>
              <div><dt>Analytical database</dt><dd>DuckDB · connected</dd></div>
            </dl>
            <p>Last checked {connection.checked.toLocaleTimeString()}</p>
          </>}
          {connection.state === "unavailable" && <p>RetailOS could not confirm access to local storage. Check the connection again.</p>}
        </div>
        <button onClick={check} disabled={connection.state === "checking"}>Check connection</button>
      </article>
  </>;
}

const modules = ["Retail", "Inventory", "Data", "Analytics", "AI"];

function Workspace() {
  const [identity, setIdentity] = useState<Identity>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [page, setPage] = useState("Overview");
  const [leaving, setLeaving] = useState(false);
  const refresh = useCallback(async () => {
    setError("");
    try {
      const state = await api<Identity>("/auth/state");
      setIdentity(state);
      if (!state.user) setPage("Overview");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not connect to the local workspace.");
    }
  }, []);
  useEffect(() => {
    void refresh();
    window.addEventListener("retailos-session-ended", refresh);
    return () => window.removeEventListener("retailos-session-ended", refresh);
  }, [refresh]);
  const user = identity?.user;
  useEffect(() => {
    if (!user) return;
    const timer = window.setInterval(refresh, 60_000);
    window.addEventListener("focus", refresh);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", refresh); };
  }, [Boolean(user), refresh]);

  if (!user) return <main>
    <header><span className="brand">RetailOS</span><span>Local workspace</span></header>
    {error ? <section className="login"><article><p role="alert">{error}</p>
      <button onClick={refresh}>Try again</button></article></section>
      : identity ? <Login enroll={identity.enrollment_required} refresh={refresh} notice={notice} />
        : <section className="login" role="status">Opening the workspace…</section>}
  </main>;

  const owner = user.roles.includes("owner");
  function item(name: string) {
    return <button key={name} aria-current={page === name ? "page" : undefined} onClick={() => setPage(name)}>
      {name}{modules.includes(name) && <small>Planned</small>}
    </button>;
  }
  async function logout() {
    setLeaving(true);
    try {
      await api("/auth/logout", "POST");
      setNotice("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign out. Try again.");
    } finally {
      setLeaving(false);
    }
  }
  return <main>
    <header><span className="brand">RetailOS</span><span>Local workspace</span></header>
    <div className="shell">
      <aside>
        <div className="identity"><strong>{user.username}</strong>
          <span>{user.roles.map(role => roleName[role] || role).join(", ")}</span></div>
        <nav aria-label="Workspace">{["Overview", ...modules, "Account", ...(owner ? ["Users"] : [])].map(item)}</nav>
        <button disabled={leaving} onClick={logout}>Sign out</button>
      </aside>
      <section className="content">
        {error && <p role="alert">{error}</p>}
        {page === "Overview" ? <Status /> : <>
          <h1>{page}</h1>
          {page === "Account" ? <ChangePassword signedOut={async () => {
            setNotice("Password changed. Sign in with your new password.");
            await refresh();
          }} /> : page === "Users" && owner ? <ManageUsers currentId={user.id} refresh={refresh} />
            : <article><p>This module is planned for a later stage.</p></article>}
        </>}
      </section>
    </div>
  </main>;
}

createRoot(document.getElementById("root")!).render(<Workspace />);
