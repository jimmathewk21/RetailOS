import { useCallback, useEffect, useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import { money, value } from "./retail-shared";

type Settings = {
  seed: number; stores: number; products: number; customers: number; start: string; end: string;
  orders_per_store_day: number; scenario: string;
};
type Estimate = { days: number; baseline_visits: number; maximum_visits: number; maximum_sale_lines: number; truth_rows: number };
type Result = {
  run_id: string; version: number; status: string; config: Settings; message?: string;
  summary?: {
    stores: number; products: number; customers: number; orders: number; movements: number;
    reversals?: number; shipments?: number; net_revenue_minor: number; reconciled: boolean;
  };
  generation_seconds?: number; publication_seconds?: number; publication?: { published_at: string };
};
type Status = {
  mode: "live" | "synthetic"; next: "live" | "synthetic"; dataset: Result | null; job: Result | null;
  progress: { phase?: string; days?: number; counts?: Record<string, number> };
};

const endpoint = "/synthetic";
const quantities = new Intl.NumberFormat("en-IN");
const presets = {
  quick: { stores: 2, products: 30, customers: 100, days: 30, visits: 10 },
  business: { stores: 3, products: 75, customers: 500, days: 120, visits: 20 },
};
const active = new Set(["queued", "generating", "reconciling", "publishing"]);
const utcDate = (daysAgo: number) => new Date(Date.now() - daysAgo * 86400000).toISOString().slice(0, 10);

export function SyntheticData({ sandbox }: { sandbox: boolean }) {
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [preset, setPreset] = useState<"quick" | "business" | "custom">("quick");
  const [settings, setSettings] = useState<Settings>(() => presetSettings("quick"));
  const [preview, setPreview] = useState<Estimate>();
  const [cancelling, setCancelling] = useState(false);
  const busy = active.has(status?.job?.status ?? "");
  const refresh = useCallback(async () => {
    try {
      setStatus(await api<Status>(endpoint));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load generator status.");
    }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(refresh, 750);
    return () => window.clearInterval(timer);
  }, [busy, refresh]);

  function presetSettings(name: "quick" | "business"): Settings {
    const options = presets[name];
    return { seed: 173, stores: options.stores, products: options.products, customers: options.customers,
      start: utcDate(options.days), end: utcDate(1), orders_per_store_day: options.visits, scenario: "balanced" };
  }
  function change<K extends keyof Settings>(key: K, next: Settings[K]) {
    setSettings(config => ({ ...config, [key]: next }));
    setPreset("custom");
    setPreview(undefined);
  }
  const dataset = status?.dataset;
  const next = status?.next;
  const pendingSwitch = Boolean(status && status.next !== status.mode);
  const confirmation = dataset ? "REPLACE" : "GENERATE";
  const fields = [
    ["seed", "Random seed", 0, 2147483647], ["stores", "Stores", 1, 5], ["products", "Products", 6, 150],
    ["customers", "Customers", 1, 1000], ["orders_per_store_day", "Daily visits per store", 1, 25],
  ] as const;

  return <article className="synthetic-generator">
    <div className="workspace-heading"><div><h2>Synthetic retail data</h2>
      <p>{sandbox ? "This sandbox has its own database and accounts."
        : "Build a reproducible dataset in a separate sandbox with its own owner account."}</p></div>
      <span className={`stock-badge ${sandbox ? "stock-low" : "stock-in"}`}>{sandbox ? "Synthetic sandbox" : "Primary workspace"}</span>
    </div>
    {error && <p role="alert">{error} <button className="button-secondary" onClick={refresh}>Retry status</button></p>}
    {!status && !error && <p role="status">Loading generator status…</p>}
    {status && !sandbox && !busy && !pendingSwitch && <>
      <label>Dataset preset<select name="simulationPreset" value={preset} onChange={event => {
        const next = event.target.value as typeof preset;
        setPreset(next);
        if (next !== "custom") setSettings(presetSettings(next));
        setPreview(undefined);
        setNotice("");
      }}><option value="quick">Quick Demo</option><option value="business">Business Simulation</option>
        <option value="custom">Custom</option></select></label>
      <Form submit="Preview volume" onSave={async () => {
        const estimatedDays = (Date.parse(settings.end) - Date.parse(settings.start)) / 86400000 + 1;
        if (estimatedDays < 7 || estimatedDays > 180) throw new Error("Choose 7–180 complete UTC days.");
        if (estimatedDays * settings.stores * settings.orders_per_store_day > 9000) {
          throw new Error("Reduce stores, dates or daily intensity to at most 9,000 baseline visits.");
        }
        setNotice("");
        setPreview(await api<Estimate>(endpoint + "/preview", "POST", settings));
      }}>
        <div className="bi-filters">
          {fields.map(([key, label, min, max]) => <label key={key}>{label}<input name={key} type="number"
            min={min} max={max} step="1" value={Number.isNaN(settings[key]) ? "" : settings[key]}
            onChange={event => change(key, event.currentTarget.valueAsNumber)} required /></label>)}
          <label>Start date (UTC)<input name="simulationStart" type="date" value={settings.start} min="2000-01-01"
            max={utcDate(1)} onChange={event => change("start", event.target.value)} required /></label>
          <label>End date (UTC)<input name="simulationEnd" type="date" value={settings.end} min={settings.start}
            max={utcDate(1)} onChange={event => change("end", event.target.value)} required /></label>
          <label>Scenario<select name="scenario" value={settings.scenario} onChange={event => change("scenario", event.target.value)}>
            <option value="balanced">Balanced retail</option><option value="disruption">Supply disruption</option>
          </select></label>
        </div>
      </Form>
      {preview && <div className="synthetic-preview">
        <h3>Estimated volume</h3>
        <p>{preview.days} days · {quantities.format(preview.baseline_visits)} baseline shopping visits · up to {quantities.format(preview.maximum_sale_lines)} sales lines.
          Actual orders depend on demand and available stock.</p>
        {dataset && <p>A successful replacement will become the selectable sandbox. Create the owner sign-in for the replacement below.</p>}
        <Form submit="Start generation" onSave={async data => {
          const job = await api<Result>(endpoint + "/runs", "POST", {
            config: settings, confirmation: value(data, "confirmation"),
            account: { username: value(data, "sandboxUsername"), password: value(data, "sandboxPassword") },
          });
          setPreview(undefined);
          setCancelling(false);
          setStatus(previous => previous && { ...previous, job, progress: {} });
          void refresh();
        }}>
          <div className="bi-filters">
            <label>Sandbox owner username<input name="sandboxUsername" autoComplete="off" pattern="[A-Za-z0-9_.\-]{3,64}" required /></label>
            <label>Sandbox owner password<input name="sandboxPassword" type="password" autoComplete="new-password" minLength={12} maxLength={128} required /></label>
            <label>Type {confirmation}<input name="confirmation" autoComplete="off" pattern={confirmation} required /></label>
          </div>
        </Form>
      </div>}
    </>}
    {status?.job && <div className="synthetic-preview">
      <h3>Last generation run</h3>
      <p><code className="wrap-id">{status.job.run_id}</code> · Generator v{status.job.version}</p>
      {busy ? <>
        <p role="status">{status.progress.phase === "publishing" ? "Publishing and reconciling the warehouse…"
          : status.progress.phase === "reconciling" ? "Checking ledger and order totals…"
          : `${status.progress.days ?? 0} simulated days committed · ${status.progress.counts?.orders ?? 0} orders posted`}</p>
        <button disabled={cancelling} className="button-secondary" onClick={async () => {
          setCancelling(true);
          try { await api(endpoint + "/cancel", "POST"); setNotice("Cancellation requested. The current transaction will finish safely."); }
          catch (err) { setError(String(err)); setCancelling(false); }
        }}>{cancelling ? "Cancellation requested" : "Cancel generation"}</button>
      </> : status.job.message ? <p role={status.job.status === "failed" ? "alert" : "status"}>{status.job.message}</p>
        : <p role="status">Generation complete. Inventory, orders and warehouse reconciled.</p>}
    </div>}
    {dataset?.summary && <div className="synthetic-preview">
      <h3>Published dataset</h3>
      <p>{dataset.config.start} – {dataset.config.end} (UTC) · Seed {dataset.config.seed}</p>
      <dl className="bi-cards">{[
        ["Stores", dataset.summary.stores], ["Products", dataset.summary.products], ["Customers", dataset.summary.customers],
        ["Orders", dataset.summary.orders], ["Stock movements", dataset.summary.movements], ["Whole-order returns", dataset.summary.reversals ?? 0],
        ["Shipments", dataset.summary.shipments ?? 0], ["Net revenue", money(dataset.summary.net_revenue_minor)],
      ].map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{typeof count === "number" ? quantities.format(count) : count}</dd></div>)}</dl>
      <p>Initial publication {dataset.publication ? new Date(dataset.publication.published_at).toLocaleString() : "unavailable"} ·
        Generation {dataset.generation_seconds}s · Publication {dataset.publication_seconds}s</p>
    </div>}
    {status && !busy && (sandbox || dataset || pendingSwitch) && <div className="actions">
      {pendingSwitch && <p role="status">Close and reopen RetailOS to open the {next === "synthetic" ? "synthetic sandbox" : "primary workspace"}.</p>}
      <Form key={String(next)} submit={pendingSwitch ? "Keep current workspace on restart"
        : sandbox ? "Open primary workspace on restart" : "Open synthetic sandbox on restart"} onSave={async () => {
        const target = pendingSwitch ? status.mode : sandbox ? "live" : "synthetic";
        await api(endpoint + "/switch", "POST", { target });
        setNotice("");
        setPreview(undefined);
        await refresh();
      }} />
    </div>}
    {notice && <p role="status">{notice}</p>}
  </article>;
}
