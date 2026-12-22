import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./workspace.css";

type Connection =
  | { state: "checking" }
  | { state: "ready"; schema: number; checked: Date }
  | { state: "unavailable" };

function Workspace() {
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
  return <main>
    <header><span className="brand">RetailOS</span><span>Local workspace</span></header>
    <section aria-labelledby="workspace-title">
      <h1 id="workspace-title">Workspace status</h1>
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
    </section>
  </main>;
}

createRoot(document.getElementById("root")!).render(<Workspace />);
