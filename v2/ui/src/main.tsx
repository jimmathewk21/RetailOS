import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import logo from "./retailos-logo.svg?no-inline";
import { ChangePassword, Form, Login, ManageUsers, OwnerRecovery } from "./accounts";
import { api, roleName } from "./api";
import type { Identity, Store } from "./api";
import { Catalog } from "./catalog";
import { DataHub } from "./data-hub";
import { Analytics } from "./analytics";
import { Predictive } from "./predictive";
import { Decisions } from "./decisions";
import { Orders } from "./sales";
import { Inventory } from "./stock";
import { Backups } from "./backups";
import { Dashboard } from "./dashboard";
import { MasterNetwork, StoreNetwork } from "./network";
import { Notifications } from "./notifications";
import { DataState, useData } from "./retail-shared";
import "./workspace.css";

const icons: Record<string, string> = {
  Network: "M12 3h4v4h-4z M4 16h4v4H4z M16 16h4v4h-4z M14 7v4H6v5 M14 11h4v5",
  Overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  Products: "M3 7l9-4 9 4v10l-9 4-9-4z M3 7l9 4 9-4 M12 11v10",
  Stores: "M4 10v11h16V10 M2 10l3-7h14l3 7z M9 21v-7h6v7",
  Customers: "M15 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M5 21v-3a7 5 0 0 1 14 0v3",
  Inventory: "M3 4h18v5H3z M5 9v11h14V9 M10 13h4",
  Orders: "M5 3h14v18l-3-2-4 2-4-2-3 2z M8 8h8 M8 12h8",
  "Data Hub": "M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0z M4 6v11a8 3 0 0 0 16 0V6 M4 12a8 3 0 0 0 16 0",
  Analytics: "M3 3v18h18 M8 16v-4 M13 16V7 M18 16V4",
  AI: "M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z",
  "Decision Centre": "M5 4h14v17H5z M9 12l2 2 4-5",
  WhatsApp: "M21 11.5a9 9 0 0 1-13 8l-5 1 1-5A9 9 0 1 1 21 11.5z M8 11h8",
  Account: "M15 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M5 21v-3a7 5 0 0 1 14 0v3",
  Users: "M12 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M3 21v-3a6 5 0 0 1 12 0v3 M17 5a3 3 0 1 1 0 6 M17 14a4 4 0 0 1 4 4v3",
  Backups: "M3 8h18v12H3z M7 8V4h10v4 M9 13h6",
  Menu: "M4 5h16v14H4z M9 5v14",
};

function Icon({ name }: { name: string }) {
  return <svg className="shell-icon" viewBox="0 0 24 24" aria-hidden="true"><path d={icons[name]} /></svg>;
}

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
      <article className="workspace-status">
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


function Workspace() {
  const [identity, setIdentity] = useState<Identity>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [page, setPage] = useState("Overview");
  const [analyticsStore, setAnalyticsStore] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [demo, setDemo] = useState("");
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
  const sandbox = identity?.workspace === "synthetic";
  const runtime = identity?.runtime;
  const isMaster = runtime === "master";
  const isStore = runtime === "store";
  const distributed = isMaster || runtime === "store";
  const runtimeLabel = isMaster ? "Master" : "Store";
  const dates = identity?.workspace_dates ?? undefined;
  const stores = useData<Store[]>(user && (page === "Orders" || page === "Inventory") ? "/stores" : null);
  useEffect(() => {
    if (!user) return;
    const timer = window.setInterval(refresh, 60_000);
    window.addEventListener("focus", refresh);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", refresh); };
  }, [Boolean(user), refresh]);

  if (!user) return <main className="signin-shell">
    <div className="signin-scene"><div className="signin-brand"><img className="brand-mark" src={logo} alt="" />
      <span className="brand">RetailOS</span>{sandbox && <span className="stock-badge stock-low">Synthetic sandbox</span>}
      {distributed && <span className="stock-badge stock-in">{runtimeLabel} runtime</span>}</div>
      <p>{sandbox ? "Fictional retail data" : "Connected. Intelligent. In Control."}</p></div>
    {error ? <section className="login"><article><p role="alert">{error}</p>
      <button onClick={refresh}>Try again</button></article></section>
      : identity ? <Login enroll={identity.enrollment_required} storeSetup={identity.store_setup} refresh={refresh} notice={notice} />
        : <section className="login" role="status">Opening the workspace…</section>}
  </main>;

  const owner = user.roles.includes("owner");
  const permission = (name: string) => owner || user.permissions.includes(name);
  const role = user.roles.map(role => roleName[role] || role).join(", ");
  function navigate(name: string) {
    if (name === "Analytics") setAnalyticsStore("");
    setPage(name);
    window.scrollTo(0, 0);
  }
  function item(name: string) {
    return <button key={name} aria-label={name} title={collapsed ? name : undefined}
      aria-current={page === name ? "page" : undefined} onClick={() => navigate(name)}>
      <Icon name={name} /><span>{name}</span>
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
  return <main className="app-shell">
    <header className="app-header">
      <div className="header-location"><button className="sidebar-toggle" onClick={() => setCollapsed(value => !value)}
        aria-label={collapsed ? "Expand navigation" : "Collapse navigation"} aria-controls="workspace-navigation"
        aria-expanded={!collapsed}><Icon name="Menu" /></button>
        <img className="brand-mark" src={logo} alt="" /><span className="brand">RetailOS</span>
        {sandbox && <span className="stock-badge stock-low">Synthetic sandbox</span>}
        {distributed && <span className="stock-badge stock-in">{runtimeLabel} runtime</span>}
        <span className="header-page">{!isStore && page === "Overview" && permission("analytics.read") ? "Executive dashboard" : page}</span>
      </div>
      <div className="header-account"><span><strong>{user.username}</strong><small>{role}</small></span>
        <button className="button-secondary" disabled={leaving} onClick={logout}>Sign out</button></div>
    </header>
    <div className={collapsed ? "shell shell-collapsed" : "shell"}>
      <aside>
        <img className="brand-mark sidebar-brand" src={logo} alt="RetailOS" />
        <nav id="workspace-navigation" aria-label="Workspace">{(distributed
          ? ["Overview", ...(owner ? ["Network", ...(isMaster ? ["Stores", "Products"] : []), "Users"] : []),
          ...(isStore && identity?.store_ready && (permission("retail.read") || permission("analytics.read")) ? ["Inventory", "Orders"] : []),
          ...(isMaster && permission("analytics.read") ? ["Analytics"] : []),
          ...(isMaster && permission("ai.read") ? ["AI"] : []),
          ...(isMaster && permission("decisions.read") ? ["Decision Centre"] : []),
          ...(isMaster && permission("notifications.read") ? ["WhatsApp"] : []), "Account"]
          : ["Overview", "Products", "Stores", ...(permission("retail.read") ? ["Customers"] : []),
          "Inventory", "Orders", ...(owner ? ["Data Hub"] : []), ...(permission("analytics.read") ? ["Analytics"] : []),
          ...(permission("ai.read") ? ["AI"] : []), ...(!sandbox && permission("decisions.read") ? ["Decision Centre"] : []),
          ...(!sandbox && permission("notifications.read") ? ["WhatsApp"] : []),
          "Account", ...(owner ? sandbox ? ["Users"] : ["Users", "Backups"] : [])]).map(item)}</nav>
      </aside>
      <section className="content">
        {error && <p role="alert">{error}</p>}
        {isStore && (page === "Overview" || page === "Network") ? <>
          <StoreNetwork owner={owner} canSync={permission("retail.write")} refreshIdentity={refresh} />
          {page === "Overview" && <Status />}
        </> : isMaster && page === "Network" && owner
          ? <MasterNetwork manageStores={() => navigate("Stores")} openReport={store => {
            setAnalyticsStore(store);
            setPage("Analytics");
            window.scrollTo(0, 0);
          }} />
        : isMaster && page === "Overview" ? <>
          {permission("analytics.read") ? <Dashboard analytics decisions={false} navigate={navigate} network />
            : <article><h1>Master workspace</h1><p>Your account has no reporting access.</p></article>}
          <Status />
        </> : page === "Overview" ? <><Dashboard analytics={permission("analytics.read")} decisions={!sandbox && permission("decisions.read")}
          navigate={navigate} dates={dates} /><Status />
          {owner && <article><h2>Demonstration data</h2>
            <p>Add a synthetic store, three products, one customer and opening stock to this workspace.</p>
            <Form submit="Load demonstration data" message={demo} onSave={async () => {
              const result = await api<{ created: boolean }>("/demo", "POST");
              setDemo(result.created ? "Demonstration data added." : "Demonstration data is already present.");
            }} />
          </article>}
          {owner && !sandbox && <p>Set up an offline recovery credential in Account and keep a current backup.</p>}
        </> : page === "Products" || page === "Stores" || page === "Customers"
          ? <Catalog key={page} kind={page} owner={owner} />
          : page === "Inventory" ? <DataState load={stores}>{items => <Inventory stores={items} writable={permission("inventory.write")} network={isStore} />}</DataState>
          : page === "Orders" ? <DataState load={stores}>{items => <Orders stores={items} sandbox={sandbox} network={isStore} userId={user.id}
            canPost={permission("retail.write")} canReverse={permission("orders.reverse")} />}</DataState>
          : page === "Data Hub" && owner ? <DataHub sandbox={sandbox} />
          : page === "Analytics" && permission("analytics.read") ? <Analytics key={analyticsStore} owner={owner} dates={dates}
            network={isMaster} initialStore={analyticsStore} />
          : page === "AI" && permission("ai.read") ? <Predictive owner={owner} network={isMaster} />
          : page === "Decision Centre" && permission("decisions.read")
            ? <Decisions owner={owner} manager={permission("decisions.manage")} network={isMaster} />
          : page === "WhatsApp" && permission("notifications.read") ? <Notifications owner={owner} />
          : page === "Backups" && owner ? <Backups />
          : <>
          <h1>{page}</h1>
          {page === "Account" ? <>{owner && <OwnerRecovery />}<ChangePassword signedOut={async () => {
            setNotice("Password changed. Sign in with your new password.");
            await refresh();
          }} /></> : page === "Users" && owner ? <ManageUsers currentId={user.id} refresh={refresh} />
            : <article><p>This module is planned for a later stage.</p></article>}
        </>}
      </section>
    </div>
  </main>;
}

createRoot(document.getElementById("root")!).render(<Workspace />);
