import { createContext, useContext, useState } from "react";
import type { ReactNode } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { ReportingDates } from "./api";
import { DataState, money, Table, useData, value } from "./retail-shared";

type Sale = {
  event_lines: number; revenue_minor: number; profit_minor: number; units: number;
  orders: number; reversed_orders: number; margin: number | null; average_order_minor: number | null;
};
type Period = Sale & { period: string; growth?: number | null; complete?: boolean };
type Product = Sale & { id: string; sku: string; name: string; category: string };
type Report = {
  summary: Sale; daily: Period[]; monthly: Period[];
  cities: (Sale & { city: string; contribution: number | null })[];
  stores: (Sale & { id: string; name: string; city: string })[];
  products_revenue: Product[]; products_units: Product[];
  categories: (Sale & { category: string })[];
  inventory: { balances: number; units: number; low: number; out_of_stock: number; observed_days: number;
    covered_days: number; average_inventory_minor: number | null; turnover: number | null };
  stock_exceptions: { store: string; sku: string; name: string; quantity: number; threshold: number }[];
  delivery: { shipments: number; completed: number; average_days: number | null; on_time: number;
    pending: number; delayed: number; on_time_rate: number | null } | null;
  seasonal_categories: { period: string; category: string; units: number }[];
  seasonal_products: { period: string; id: string; sku: string; name: string; units: number }[];
  acquisition: { period: string; new: number; returning: number }[] | null;
  customer_value: { revenue_minor: number; profit_minor: number; buyers: number; repeat_buyers: number;
    customers_with_activity: number; purchases: number; repeat_rate: number | null;
    average_value_minor: number | null; frequency: number | null } | null;
  basket_orders: number;
  pairs: { a: string; b: string; a_name: string; b_name: string; a_sku: string; b_sku: string; frequency: number;
    support: number | null; a_confidence: number | null; b_confidence: number | null; lift: number | null }[];
};
type Demo = { start: string; end: string };
export type AnalyticsWorkspace = {
  freshness: { published_at: string | null; pending: boolean; event_sequence: number | null };
  coverage?: { start: string; end: string; requested_end: string };
  scope: "all" | "assigned"; demo: Demo | null; report: Report | null;
  options: { stores: { id: string; name: string; code: string; city: string }[];
    products: { id: string; sku: string; name: string }[]; categories: string[] };
};

const sections = [
  { label: "Sales", panels: ["Overview", "Revenue", "Cities & stores", "Products"] },
  { label: "Operations", panels: ["Inventory", "Delivery", "Seasonal demand"] },
  { label: "Customers", panels: ["Acquisition", "Customer value", "Market baskets"] },
] as const;
type Panel = typeof sections[number]["panels"][number];
const dateLabel = (value: string) => new Intl.DateTimeFormat("en-IN", {
  day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
}).format(new Date(value + "T00:00:00Z"));
const monthLabel = (value: string) => new Intl.DateTimeFormat("en-IN", {
  month: "short", year: "numeric", timeZone: "UTC",
}).format(new Date(value + "T00:00:00Z"));
const number = (n: number, digits = 0) => n.toLocaleString("en-IN", { maximumFractionDigits: digits });
const safe = (n: number | null | undefined, format: (n: number) => string) =>
  n != null && Number.isFinite(n) ? format(n) : "Unavailable";
const percent = (n: number | null | undefined) => safe(n, n => number(n * 100, 1) + "%");
const amount = (n: number | null) => safe(n, money);

function initialFilters() {
  const today = new Date();
  return { end: today.toISOString().slice(0, 10),
    start: new Date(today.valueOf() - 119 * 86400000).toISOString().slice(0, 10),
    store: "", city: "", product: "", category: "", limit: "10" };
}

function Cards({ items }: { items: [string, ReactNode][] }) {
  return <dl className="bi-cards">{items.map(([label, result]) =>
    <div key={label}><dt>{label}</dt><dd>{result}</dd></div>)}</dl>;
}

export function Bars({ title, points, format }: {
  title: string; points: { label: string; value: number }[]; format: (n: number) => string;
}) {
  const scale = Math.max(1, ...points.map(point => Math.abs(point.value)));
  return <figure className="bi-chart" aria-label={title}>
    <figcaption>{title}</figcaption>
    {points.map(point => <div className="bi-bar-row" key={point.label}>
      <span>{point.label}</span>
      <div className="bi-track" aria-hidden="true">
        <span className={point.value < 0 ? "negative" : ""} style={{ width: Math.abs(point.value) / scale * 50 + "%" }} />
      </div>
      <strong>{format(point.value)}</strong>
    </div>)}
  </figure>;
}

type ChartPoint = { label: string; values: number[] };

function ReportChart({ title, unit, points, format, series }: {
  title: string; unit: string; points: ChartPoint[]; format: (n: number) => string; series?: [string, string];
}) {
  const [pinned, setPinned] = useState<number>();
  const [active, setActive] = useState<number>();
  if (!points.length) return null;
  const values = points.flatMap(point => point.values);
  const minimum = Math.min(0, ...values);
  const maximum = Math.max(0, ...values);
  const range = maximum - minimum;
  const position = (n: number) => range ? (n - minimum) / range * 100 : 0;
  const selected = active ?? pinned;
  const describe = (point: ChartPoint) => point.values.map((n, i) =>
    (series ? series[i] + " " : "") + format(n)).join(" · ");
  return <figure className="report-chart">
    <figcaption><strong>{title}</strong><span>{unit}</span></figcaption>
    {series && <ul className="chart-legend">{series.map((label, i) =>
      <li key={label}><span className={`chart-series-${i}`} aria-hidden="true" />{label}</li>)}</ul>}
    <div className="chart-axis" aria-hidden="true">
      <div><span>{format(minimum)}</span>{maximum !== minimum && <span>{format(maximum)}</span>}</div>
    </div>
    {points.map((point, i) => <button key={i} type="button" className="report-chart-row"
      aria-label={point.label + " · " + describe(point)} aria-pressed={pinned === i}
      onFocus={() => setActive(i)} onBlur={() => setActive(undefined)}
      onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(undefined)}
      onClick={() => setPinned(pinned === i ? undefined : i)}>
      <span>{point.label}</span>
      <span className="chart-plot" aria-hidden="true">
        <i style={{ left: position(0) + "%" }} />
        {point.values.map((n, j) => <span className="chart-lane" key={j}>
          <span className={n < 0 ? "chart-negative" : `chart-series-${j}`}
            style={{ left: position(Math.min(0, n)) + "%", width: Math.abs(position(n) - position(0)) + "%" }} />
        </span>)}
      </span>
      <span>{point.values.map(n => format(n)).join(" / ")}</span>
    </button>)}
    <p className="chart-readout">{selected === undefined ? "Select a bar to keep its values in view."
      : <><strong>{points[selected].label}</strong> · {describe(points[selected])}</>}</p>
  </figure>;
}

function MetricChart({ points, ...props }: {
  title: string; unit: string; points: { label: string; value: number }[]; format: (n: number) => string;
}) {
  return <ReportChart {...props} points={points.map(point => ({ label: point.label, values: [point.value] }))} />;
}

const ExportContext = createContext<string[][]>([]);

function csvCell(value: string | number) {
  if (typeof value === "number") return String(value);
  const clean = /^[\s\u0000-\u001f\ufeff]*[=+@-]|^[\t\r\n]/.test(value) ? "'" + value : value;
  return '"' + clean.replaceAll('"', '""') + '"';
}

function ReportTable({ columns, records, empty }: {
  columns: string[]; records: { id: string; cells: (string | number)[] }[]; empty: string;
}) {
  const metadata = useContext(ExportContext);
  const label = columns[0].toLowerCase().replaceAll(" ", "-");
  function download() {
    const csv = [...metadata, [], columns, ...records.map(row => row.cells)]
      .map(row => row.map(csvCell).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `retailos-${label}.csv`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <>
    <Table columns={columns} records={records} empty={empty} />
    {records.length > 0 && <button className="button-secondary report-export" onClick={download}
      aria-label={`Export ${columns[0]} table CSV`}>Export table CSV</button>}
  </>;
}

function Revenue({ data }: { data: Report }) {
  const [daily, setDaily] = useState(false);
  const [offset, setOffset] = useState(0);
  if (!data.summary.event_lines) return <><h2>Revenue trend</h2><p>No sales or reversals match these filters.</p></>;
  const all = daily ? data.daily : data.monthly;
  const page = daily ? all.slice(Math.max(0, all.length - offset - 31), all.length - offset) : all;
  const label = daily ? dateLabel : monthLabel;
  return <>
    <h2>Revenue trend</h2>
    <label>Interval<select value={daily ? "daily" : "monthly"} onChange={event => {
      setDaily(event.target.value === "daily"); setOffset(0);
    }}><option value="monthly">Monthly</option><option value="daily">Daily</option></select></label>
    <MetricChart key={String(daily) + offset} title={daily ? "Daily net revenue" : "Monthly net revenue"} unit="INR (₹)"
      points={page.map(row => ({ label: label(row.period), value: row.revenue_minor }))} format={money} />
    {daily && <div className="actions">
      {offset + 31 < all.length && <button onClick={() => setOffset(offset + 31)}>Earlier days</button>}
      {offset > 0 && <button onClick={() => setOffset(offset - 31)}>Later days</button>}
    </div>}
    <ReportTable columns={["Period", "Net revenue", "Net units", "Posted orders", "Reversals", "Posted AOV", "Gross profit", "Margin",
      ...(!daily ? ["Calendar growth"] : [])]}
    empty="No periods match these filters." records={page.map(row => ({ id: row.period, cells: [
      label(row.period) + (row.complete === false ? " · partial" : ""), money(row.revenue_minor), row.units,
      row.orders, row.reversed_orders, amount(row.average_order_minor), money(row.profit_minor), percent(row.margin),
      ...(!daily ? [percent(row.growth)] : []),
    ] }))} />
  </>;
}

function ProductRanking({ title, rows }: { title: string; rows: Product[] }) {
  return <><h3>{title}</h3><ReportTable columns={["Product", "Category", "Net revenue", "Net units", "Gross profit"]}
    empty="No matching product sales." records={rows.map(row => ({ id: row.id,
      cells: [row.name + " · " + row.sku, row.category, money(row.revenue_minor), row.units, money(row.profit_minor)],
    }))} /></>;
}

function Content({ panel, data }: { panel: Panel; data: Report }) {
  const summary = data.summary;
  switch (panel) {
    case "Overview": return <>
      <h2>Executive overview</h2>
      {summary.event_lines > 0 ? <>
        <Cards items={[["Net revenue", money(summary.revenue_minor)], ["Gross profit", money(summary.profit_minor)],
          ["Net units sold", number(summary.units)], ["Posted orders", number(summary.orders)],
          ["Posted order average", amount(summary.average_order_minor)], ["Gross margin", percent(summary.margin)]]} />
        <MetricChart title="Monthly net revenue" unit="INR (₹)" points={data.monthly.map(row => (
          { label: monthLabel(row.period), value: row.revenue_minor }))} format={money} />
      </> : <p>No sales or reversals match these filters in the published snapshot.</p>}
    </>;
    case "Revenue": return <Revenue data={data} />;
    case "Cities & stores": return <>
      <h2>City and store performance</h2>
      <MetricChart title="Leading cities by net revenue" unit="INR (₹)" format={money}
        points={data.cities.slice(0, 8).map(row => ({ label: row.city, value: row.revenue_minor }))} />
      <ReportTable columns={["City", "Net revenue", "Net units", "Posted orders", "Revenue share"]}
        empty="No matching city sales." records={data.cities.map(row => ({ id: row.city,
          cells: [row.city, money(row.revenue_minor), row.units, row.orders, percent(row.contribution)] }))} />
      <h3>Stores</h3><ReportTable columns={["Store", "City", "Net revenue", "Net units", "Posted orders"]}
        empty="No matching store sales." records={data.stores.map(row => ({ id: row.id,
          cells: [row.name, row.city || "Unspecified", money(row.revenue_minor), row.units, row.orders] }))} />
    </>;
    case "Products": return <>
      <h2>Product performance</h2>
      <MetricChart title="Leading products by net revenue" unit="INR (₹)" format={money}
        points={data.products_revenue.slice(0, 8).map(row => ({ label: row.name + " · " + row.sku, value: row.revenue_minor }))} />
      <ProductRanking title="Ranked by net revenue" rows={data.products_revenue} />
      <ProductRanking title="Ranked by net units" rows={data.products_units} />
      <h3>Categories</h3><ReportTable columns={["Category", "Net revenue", "Net units", "Gross profit"]}
        empty="No matching category sales." records={data.categories.map(row => ({ id: row.category,
          cells: [row.category, money(row.revenue_minor), row.units, money(row.profit_minor)] }))} />
    </>;
    case "Inventory": return <>
      <h2>Inventory intelligence</h2>
      <h3>Historical turnover for the selected dates</h3>
      <Cards items={[["Period turnover", safe(data.inventory.turnover, n => number(n, 3) + "×")],
        ["Average closing inventory value", amount(data.inventory.average_inventory_minor)],
        ["Days with complete valuation", number(data.inventory.covered_days) + " / " + data.daily.length]]} />
      {data.inventory.turnover === null && <p className="bi-notice">Turnover unavailable. It requires observed closing balances, complete historical cost coverage and a positive average inventory valuation.</p>}
      <h3>Current inventory at publication</h3>
      {data.inventory.balances > 0 ? <Cards items={[["Units on hand", number(data.inventory.units)],
        ["Low-stock balances", number(data.inventory.low)], ["Out-of-stock balances", number(data.inventory.out_of_stock)]]} />
        : <p>No current balances match these filters.</p>}
      <ReportTable columns={["Store", "Product", "On hand", "Threshold"]} empty="No stock exceptions match these filters."
        records={data.stock_exceptions.map(row => ({ id: row.store + "/" + row.sku, cells: [
          row.store, row.name + " · " + row.sku, row.quantity, row.threshold,
        ] }))} />
    </>;
    case "Delivery": return !data.delivery ? <><h2>Delivery performance</h2>
      <p>Unavailable. Stores do not synchronize shipments.</p></> : <>
      <h2>Delivery performance</h2>
      <p>Shipments are grouped by ship date. Product and category filters do not apply to shipment records.</p>
      {data.delivery.shipments ? <><Cards items={[["Completed shipments", data.delivery.completed],
        ["On-time completion rate", percent(data.delivery.on_time_rate)],
        ["Average completed duration", safe(data.delivery.average_days, n => number(n, 1) + " days")],
        ["Still pending at period end", data.delivery.pending], ["Pending and overdue", data.delivery.delayed]]} />
        <MetricChart title="Shipment status at period end" unit="Shipments" format={number} points={[
          { label: "Completed", value: data.delivery.completed }, { label: "Pending", value: data.delivery.pending },
        ]} />
        <ReportTable columns={["Observation", "Shipments"]} empty="No shipment observations." records={[
          { id: "total", cells: ["Shipped during the period", data.delivery.shipments] },
          { id: "completed", cells: ["Completed by period end", data.delivery.completed] },
          { id: "ontime", cells: ["Completed on time", data.delivery.on_time] },
          { id: "pending", cells: ["Pending at period end", data.delivery.pending] },
          { id: "delayed", cells: ["Pending and overdue", data.delivery.delayed] },
        ]} /></>
        : <p>No shipment observations match this period and location.</p>}
    </>;
    case "Seasonal demand": return <>
      <h2>Historical demand</h2>
      <p>Monthly observed net units, including reversals in their recorded month.</p>
      {summary.event_lines > 0 && <MetricChart title="Monthly net units" unit="Units"
        points={data.monthly.map(row => ({ label: monthLabel(row.period), value: row.units }))} format={number} />}
      <ReportTable columns={["Month", "Category", "Net units"]} empty="No category demand observed."
        records={data.seasonal_categories.map(row => ({ id: row.period + "/" + row.category,
          cells: [monthLabel(row.period), row.category, row.units] }))} />
      <h3>Ranked product demand by month</h3>
      <ReportTable columns={["Month", "Product", "Net units"]} empty="No product demand observed."
        records={data.seasonal_products.map(row => ({ id: row.period + "/" + row.id,
          cells: [monthLabel(row.period), row.name + " · " + row.sku, row.units] }))} />
    </>;
    case "Acquisition": return !data.acquisition || !data.customer_value ? <><h2>Customer acquisition</h2>
      <p>Unavailable. Store checkout records guest sales.</p></> : <>
      <h2>Customer acquisition</h2>
      <p>Acquisition is based on the earliest valid purchase visible in the selected locations. Purchases before the available history may be missing.</p>
      {data.customer_value.buyers > 0 ? <>
        <ReportChart title="New and returning buyers by month" unit="Distinct identified buyers" format={number}
          series={["New buyers", "Returning buyers"]} points={data.acquisition.map(row => ({
            label: monthLabel(row.period), values: [row.new, row.returning],
          }))} />
        <ReportTable columns={["Month", "New buyers", "Returning buyers"]} empty="No periods match these filters."
          records={data.acquisition.map(row => ({ id: row.period, cells: [monthLabel(row.period), row.new, row.returning] }))} />
      </> : <p>No identified buyers with valid orders match these filters.</p>}
    </>;
    case "Customer value": return !data.customer_value ? <><h2>Historical realized customer value</h2>
      <p>Unavailable. Store checkout records guest sales.</p></> : <>
      <h2>Historical realized customer value</h2>
      <p>Revenue and gross profit from identified customer activity during the reported period.</p>
      {data.customer_value.customers_with_activity ? <Cards items={[
        ["Identified customer revenue", money(data.customer_value.revenue_minor)],
        ["Identified customer gross profit", money(data.customer_value.profit_minor)],
        ["Average realized value", amount(data.customer_value.average_value_minor)],
        ["Purchases per buyer", safe(data.customer_value.frequency, n => number(n, 2))],
        ["Repeat buyer share", percent(data.customer_value.repeat_rate)],
        ["Identified buyers", data.customer_value.buyers],
      ]} /> : <p>No identified customer activity matches these filters.</p>}
    </>;
    case "Market baskets": return <>
      <h2>Market basket insights</h2>
      <p>{number(data.basket_orders)} eligible orders. Reversed orders are excluded. Product filters select eligible orders, including their co-purchased items. Confidence is directional.</p>
      <MetricChart title="Most frequent product pairs" unit="Orders containing both items" format={number}
        points={data.pairs.slice(0, 8).map(row => ({ label: row.a_sku + " + " + row.b_sku, value: row.frequency }))} />
      <ReportTable columns={["Product A", "Product B", "Together", "Support", "A → B", "B → A", "Lift"]}
        empty="No eligible orders contain a matching pair." records={data.pairs.map(row => ({ id: row.a + "/" + row.b, cells: [
          row.a_name + " · " + row.a_sku, row.b_name + " · " + row.b_sku, row.frequency, percent(row.support),
          percent(row.a_confidence), percent(row.b_confidence), safe(row.lift, n => number(n, 3) + "×"),
        ] }))} />
    </>;
  }
}

export function Analytics({ owner, dates, network = false, initialStore = "" }: {
  owner: boolean; dates?: ReportingDates; network?: boolean; initialStore?: string;
}) {
  const [filters, setFilters] = useState(() => ({ ...initialFilters(), ...dates, store: initialStore }));
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState("");
  const [panel, setPanel] = useState<Panel>("Overview");
  const [options, setOptions] = useState<AnalyticsWorkspace["options"]>();
  const load = useData<AnalyticsWorkspace>("/analytics?" + new URLSearchParams(Object.entries(filters).filter(([, v]) => v)), version);
  const choices = load.data?.options ?? options;
  const coverage = load.data?.coverage;
  const published = load.data?.freshness.published_at;
  const store = choices?.stores.find(item => item.id === filters.store);
  const product = choices?.products.find(item => item.id === filters.product);
  const storeLabel = store ? store.name + " (" + store.code + ")" : "All accessible stores";
  const productLabel = product ? product.name + " (" + product.sku + ")" : "All products";
  const pending = load.data?.freshness.pending;
  const refresh = () => {
    if (load.data) setOptions(load.data.options);
    setVersion(v => v + 1);
  };

  const metadata = [
    ["Report", panel], ["Requested UTC dates", filters.start, filters.end],
    ["Reported UTC dates", coverage?.start ?? "", coverage?.end ?? ""],
    ["Store", storeLabel], ["City", filters.city || "All cities"],
    ["Product", productLabel], ["Category", filters.category || "All categories"],
    ["Ranking limit", filters.limit], ["Published at", published ?? ""],
    ["Publication", pending ? "Stale snapshot; updates pending" : "Current at last check"],
  ];
  return <div className="operations-workspace">
    <header className="workspace-banner"><div><h1>Analytics</h1>
      <p>{network ? "Consolidated sales and inventory from the published warehouse." : "Sales, operations and customer reporting from the published warehouse."}</p></div>
      <button className="button-secondary" onClick={refresh}>Reload analytics</button>
    </header>
    <article className="bi-controls">
      <div className="workspace-heading"><div><h2>Reporting scope</h2>
        <p>{dateLabel(filters.start)} – {dateLabel(filters.end)} (UTC) · {storeLabel}
          {filters.city && " · " + filters.city}{filters.product && " · " + productLabel}
          {filters.category && " · " + filters.category}</p></div>
        {load.data && <span className={`stock-badge ${pending ? "stock-low" : "stock-in"}`}>
          {pending ? published ? "Stale publication" : "Pending first publication" : "Publication current"}
        </span>}
      </div>
      <details className="report-filters"><summary>Report filters</summary>
      <Form key={JSON.stringify(filters)} submit="Apply filters" onSave={async data => {
        const next = { start: value(data, "start"), end: value(data, "end"), store: value(data, "store"),
          city: value(data, "city"), product: value(data, "product"), category: value(data, "category"), limit: value(data, "limit") };
        if (next.start > next.end) throw new Error("The start date must precede or equal the end date.");
        refresh();
        setFilters(next);
      }}>
        <div className="bi-filters">
          <label>Start date<input type="date" name="start" defaultValue={filters.start} required /></label>
          <label>End date<input type="date" name="end" defaultValue={filters.end} required /></label>
          <label>Store<select name="store" defaultValue={filters.store}><option value="">All accessible stores</option>
            {choices?.stores.map(store => <option key={store.id} value={store.id}>{store.name} ({store.code})</option>)}</select></label>
          <label>City<select name="city" defaultValue={filters.city}><option value="">All cities</option>
            {[...new Set(choices?.stores.map(store => store.city).filter(Boolean))].sort()
              .map(city => <option key={city}>{city}</option>)}</select></label>
          <label>Product<select name="product" defaultValue={filters.product}><option value="">All products</option>
            {choices?.products.map(product => <option key={product.id} value={product.id}>{product.name} ({product.sku})</option>)}</select></label>
          <label>Category<select name="category" defaultValue={filters.category}><option value="">All categories</option>
            {choices?.categories.map(category => <option key={category}>{category}</option>)}</select></label>
          <label>Ranking limit<input type="number" name="limit" min="1" max="50" defaultValue={filters.limit} required /></label>
        </div>
      </Form>
      </details>
      {owner && <div className="actions publication-actions">
        <Form submit="Publish analytics" onSave={async () => {
          try {
            const result = await api<{ updated: boolean }>("/data/warehouse/publish", "POST", undefined, 30000);
            setNotice(result.updated ? "Warehouse published." : "Warehouse already current.");
          } finally { refresh(); }
        }} />
        {!network && <Form submit="Load analytics demo" onSave={async () => {
          const result = await api<Demo & { created: boolean }>("/analytics/demo", "POST");
          setNotice(result.created ? "Synthetic analytics data loaded. Publish to view it." : "Analytics demo dates selected.");
          refresh();
          setFilters({ ...initialFilters(), start: result.start, end: result.end });
        }} />}
      </div>}
      {notice && <p role="status">{notice}</p>}
      <DataState load={load}>{workspace => <>
        <p className="publication-stamp">Last successful publication {published ? new Date(published).toLocaleString() : "None"}</p>
        {workspace.freshness.pending && <p className="bi-notice">{published
          ? "Warehouse updates are pending. Results reflect the last successful publication."
          : "Warehouse updates are pending. Reports will appear after the first publication."}</p>}
        {network && <p>Delivery and identified-customer reports are unavailable for synchronized guest sales.</p>}
      </>}</DataState>
    </article>
    <nav className="report-navigation" aria-label="Analytics sections">
      {sections.map(section => <div role="group" key={section.label} aria-label={section.label}>
        <span aria-hidden="true">{section.label}</span>
        <div>{section.panels.map(item => <button key={item} aria-pressed={panel === item}
          onClick={() => setPanel(item)}>{item}</button>)}</div>
      </div>)}
    </nav>
    {load.data?.report && coverage ? <article className="bi-panel">
      <p className="report-period analytics-period">Reported dates · {dateLabel(coverage.start)} – {dateLabel(coverage.end)} (UTC)
        {coverage.end < coverage.requested_end && " · through the publication date"}</p>
      <ExportContext.Provider value={metadata}>
        <Content key={panel + JSON.stringify(filters)} panel={panel} data={load.data.report} />
      </ExportContext.Provider>
    </article> : load.data && <article><p>{load.data.freshness.published_at
      ? "No published dates match this period." : "Publish the warehouse to view analytics."}</p></article>}
  </div>;
}
