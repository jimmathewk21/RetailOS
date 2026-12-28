import { useState } from "react";
import type { AnalyticsWorkspace } from "./analytics";
import type { ReportingDates, Store } from "./api";
import { DataState, money, Table, useData } from "./retail-shared";

type Report = NonNullable<AnalyticsWorkspace["report"]>;
const count = (value: number) => value.toLocaleString("en-IN");
const utcDay = (date: number) => new Date(date).toISOString().slice(0, 10);
const dateLabel = (value: string) => new Date(value + "T00:00:00Z")
  .toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

function RevenueTrend({ daily }: { daily: Report["daily"] }) {
  if (!daily.length) return <p>No days in this published period.</p>;
  const values = daily.map(day => day.revenue_minor);
  const minimum = Math.min(0, ...values);
  const maximum = Math.max(0, ...values);
  const range = maximum - minimum || 1;
  const scale = (value: number) => 136 - (value - minimum) / range * 120;
  const points = values.map((value, i) => [12 + i * 536 / Math.max(1, values.length - 1), scale(value)]);
  return <article className="dashboard-trend">
    <h2>Net revenue trend</h2>
    <p className="chart-unit">Daily revenue · INR</p>
    <figure className="trend" aria-label="Daily signed net revenue">
      <div className="trend-scale"><span>{money(maximum)}</span>{maximum !== minimum && <span>{money(minimum)}</span>}</div>
      <div className="trend-plot">
        <svg viewBox="0 0 560 150" role="img" aria-label="Net revenue trend. Exact values follow in the daily figures table.">
          <path className="trend-grid" d="M12 16H548 M12 76H548 M12 136H548" />
          <path className="trend-zero" d={`M12 ${scale(0)}H548`} />
          <polyline className="trend-line" points={points.map(point => point.join(",")).join(" ")} />
          {points.map(([x, y], i) => <circle key={daily[i].period} cx={x} cy={y} r={points.length < 40 ? 4 : 3}>
            <title>{dateLabel(daily[i].period)} · {money(values[i])}</title>
          </circle>)}
        </svg>
        <div className="trend-dates"><span>{dateLabel(daily[0].period)}</span>
          {daily.length > 1 && <span>{dateLabel(daily[daily.length - 1].period)}</span>}</div>
      </div>
    </figure>
    <details><summary>Daily figures</summary>
      <Table columns={["UTC date", "Net revenue", "Posted orders"]} empty="No days available."
        records={daily.map(day => ({ id: day.period, cells: [dateLabel(day.period), money(day.revenue_minor), count(day.orders)] }))} />
    </details>
  </article>;
}

function Rankings({ title, items }: { title: string; items: { id: string; name: string; revenue_minor: number }[] }) {
  return <article className="rankings"><h2>{title}</h2>
    {items.length ? <ol>{items.map(item => <li key={item.id}><span>{item.name}</span><strong>{money(item.revenue_minor)}</strong></li>)}</ol>
      : <p>No sales activity for this selection.</p>}
  </article>;
}

function Summary({ state }: { state: AnalyticsWorkspace }) {
  const report = state.report;
  const freshness = state.freshness;
  const hasSales = Boolean(report?.summary.event_lines);
  const metrics = report && [
    ["Net revenue", hasSales ? money(report.summary.revenue_minor) : "—"],
    ["Gross profit", hasSales ? money(report.summary.profit_minor) : "—"],
    ["Posted orders", hasSales ? count(report.summary.orders) : "—"],
    ["Average order value", report.summary.average_order_minor == null ? "—" : money(report.summary.average_order_minor)],
  ];
  return <>
    <div className="dashboard-freshness" role="status">
      <span className={freshness.pending ? "status-dot is-pending" : "status-dot"} />
      <strong>{!freshness.published_at ? "Awaiting first publication" : freshness.pending ? "Updates pending" : "Warehouse up to date"}</strong>
      {freshness.published_at && <span>Published {new Date(freshness.published_at).toLocaleString()}</span>}
    </div>
    {!report ? <article><h2>Sales and stock</h2><p>{freshness.published_at
      ? "No published data covers the selected reporting period."
      : "Publish the warehouse to view executive metrics."}</p></article> : <>
      {state.coverage && <p className="report-period">Sales period {dateLabel(state.coverage.start)} – {dateLabel(state.coverage.end)} (UTC)
        {state.coverage.end < state.coverage.requested_end && " · through the last publication"}</p>}
      <dl className="dashboard-metrics">{metrics?.map(([label, result]) => <div key={label}><dt>{label}</dt>
        <dd>{result === "—" ? <span className="metric-missing">Unavailable</span> : result}</dd></div>)}</dl>
      {!hasSales && <p className="dashboard-note">No sales or reversals match the selected period and store.</p>}
      <div className="dashboard-grid">
        {hasSales ? <RevenueTrend daily={report.daily} /> : <article><h2>Net revenue trend</h2><p>No sales trend is available.</p></article>}
        <article className="stock-summary"><h2>Inventory snapshot</h2><p>At the last warehouse publication</p>
          {report.inventory.balances ? <dl>{[
            ["Units on hand", report.inventory.units], ["Low-stock balances", report.inventory.low],
            ["Out-of-stock balances", report.inventory.out_of_stock],
          ].map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{count(Number(amount))}</dd></div>)}</dl>
            : <p>No published stock balances in this scope.</p>}
        </article>
      </div>
      <div className="dashboard-grid dashboard-rankings">
        <Rankings title="Store performance" items={report.stores.slice(0, 5)} />
        <Rankings title="Top products by net revenue" items={report.products_revenue} />
      </div>
    </>}
  </>;
}

function DecisionSummary({ navigate }: { navigate: (page: string) => void }) {
  const pending = useData<{ decisions: { id: string; product: string; store: string }[] }>("/decisions?status=pending");
  const alerts = useData<{ id: string; title: string; store: string; read: number }[]>("/decisions/notifications");
  return <article><div className="dashboard-section-heading"><div><h2>Decision activity</h2>
    <p>Across your authorized stores · independent of the sales filters</p></div>
    <button className="button-secondary" onClick={() => navigate("Decision Centre")}>Open Decision Centre</button></div>
    <div className="dashboard-decision-grid"><div><h3>Pending review</h3>
      <DataState load={pending}>{data => data.decisions.length ? <ul>{data.decisions.slice(0, 3).map(row =>
        <li key={row.id}>{row.product} · {row.store}</li>)}</ul> : <p>No proposals awaiting review.</p>}</DataState>
    </div><div><h3>Recent unread alerts</h3>
      <DataState load={alerts}>{data => {
        const unread = data.filter(row => !row.read).slice(0, 3);
        return unread.length ? <ul>{unread.map(row => <li key={row.id}>{row.title} · {row.store}</li>)}</ul>
          : <p>No unread alerts in the latest notifications.</p>;
      }}</DataState></div></div>
  </article>;
}

export function Dashboard({ analytics, decisions, navigate, dates, network = false }: {
  analytics: boolean; decisions: boolean; navigate: (page: string) => void; dates?: ReportingDates; network?: boolean;
}) {
  const [period, setPeriod] = useState(dates ? 0 : 30);
  const [store, setStore] = useState("");
  const stores = useData<Store[]>(analytics ? "/stores" : null);
  const end = Date.now();
  const range = dates && period === 0 ? dates : { start: utcDay(end - (period - 1) * 86400000), end: utcDay(end) };
  const query = new URLSearchParams({ ...range, limit: "5" });
  if (store) query.set("store", store);
  const load = useData<AnalyticsWorkspace>(analytics ? "/analytics?" + query : null);
  return <div className="dashboard">
    <div className="dashboard-hero"><h1>{analytics ? "Executive dashboard" : "Retail workspace"}</h1>
      <p>{network ? "Published sales and inventory from your authorized Stores."
        : analytics ? "Sales, stock and decisions across your authorized stores." : "View inventory, post sales and review orders."}</p>
      <button onClick={() => navigate(analytics ? "Analytics" : "Orders")}>{analytics ? "Open analytics" : "Open orders"}</button>
    </div>
    {analytics && <>
      <div className="dashboard-toolbar">
        <label>Reporting period<select value={period} onChange={event => setPeriod(Number(event.target.value))}>
          {dates && <option value={0}>Generated history (UTC)</option>}
          {[30, 90, 120].map(days => <option key={days} value={days}>Last {days} days (UTC)</option>)}
        </select></label>
        <DataState load={stores}>{items => <label>Store scope<select value={store} onChange={event => setStore(event.target.value)}>
          <option value="">All authorized stores</option>
          {items.map(item => <option key={item.id} value={item.id}>{item.name} ({item.code})</option>)}
        </select></label>}</DataState>
        <button className="button-secondary" onClick={load.retry}>Refresh dashboard</button>
      </div>
      <DataState load={load}>{state => <Summary state={state} />}</DataState>
    </>}
    {decisions && <DecisionSummary navigate={navigate} />}
  </div>;
}
