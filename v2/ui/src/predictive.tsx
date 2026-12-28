import { useEffect, useState } from "react";
import { Form } from "./accounts";
import { Bars } from "./analytics";
import { api } from "./api";
import { DataState, money, stamp, Table, useData, value } from "./retail-shared";

type Score = { samples: number; mae: number; rmse: number; wape: number | null; origins: number };
type Forecast = {
  state: "evaluated" | "fallback" | "unavailable"; method?: string; daily?: number[]; reason?: string;
  validation?: Record<string, Score>; holdout?: Record<string, Score>;
  validation_dates?: string[]; holdout_dates?: string[]; selection_mae?: number | null;
};
type ClassScore = { samples: number; positives: number; prevalence: number | null; precision?: number | null;
  recall?: number; f1?: number; balanced_accuracy?: number; average_precision?: number };
type Series = {
  product_id: string; store_id: string; product: string; store: string; stock: number;
  forecasts: Record<string, Forecast>; forecast_start: string; data_start: string; data_end: string;
  days: number; usable_days: number; unknown_stock_days: number; stockout_days: number; synthetic: boolean;
  training_seconds?: number;
  observations?: { date: string; sold: number | null; demand_usable: boolean; observed_unit_minor: number | null }[];
  excess?: { state: string; coverage_days: number | null; review_threshold_days: number; days_since_receipt: number | null };
  risk: { method: string; level: string; score: number | null; explanation: string; train: ClassScore; holdout: ClassScore };
  advice: { id: string; quantity: number; estimated_minor: number; coverage_days: number | null; urgency: string;
    lead_days: number; safety_days: number; stock: number; target_units: number; method: string; explanation: string;
    inbound?: number | null; validation_mae_units?: number | null } | null;
  anomalies: { state: string; days_compared: number; observations: {
    date: string; observed_minor: number; baseline_minor: number; lower_minor: number; upper_minor: number;
    deviation_minor: number; baseline_samples: number; explanation: string;
  }[] };
};
type PredictionReport = {
  published_at: string | null; pending: boolean; stale: boolean; source_aged: boolean;
  latest: { state: "ready" | "running" | "failed"; error: string | null; finished_at: string | null } | null;
  model: { id: string; algorithm: number; finished_at: string; published_at: string; limited: number } | null;
  stores: { id: string; name: string }[]; products: { id: string; name: string; sku: string }[];
  series: Series[];
};

const methodNames: Record<string, string> = {
  seasonal_naive: "Seasonal naive", moving_average: "Moving average", historical_average: "Historical average",
  lag_ridge: "Lagged ridge regression", small_forest: "Small random forest",
  balanced_logistic: "Balanced logistic classifier", stock_vs_three_day_demand: "Stock coverage rule",
};
const method = (name?: string) => name ? methodNames[name] ?? name : "Unavailable";
const number = (n: number) => n.toLocaleString("en-IN", { maximumFractionDigits: 2 });
const percent = (n?: number | null) => n == null ? "Unavailable" : number(n * 100) + "%";
const num = (n?: number | null) => n == null ? "Unavailable" : number(n);
const key = (row: Series) => row.store_id + "/" + row.product_id;
const datetime = (iso: string | null) => iso ? new Date(iso).toLocaleString() : "None";

function SeriesDetail({ row, stale }: { row: Series; stale: boolean }) {
  const [horizon, setHorizon] = useState("7");
  const forecast = row.forecasts[horizon];
  const advice = row.advice;
  const risk = row.risk;
  const observations = row.anomalies.observations;
  const points = forecast.daily?.map((amount, index) => ({
    label: new Date(Date.parse(row.forecast_start + "T00:00:00Z") + index * 86400000)
      .toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" }), value: amount,
  }));
  return <>
    <article><h2>{row.product} at {row.store}</h2>
      {row.synthetic && <p className="bi-notice">Synthetic demonstration series. Evaluation reflects simulated outcomes.</p>}
      <p>{row.usable_days} usable days of {row.days}, from {row.data_start} through {row.data_end} (UTC).
        {" "}{row.unknown_stock_days} days lack opening-stock evidence and {row.stockout_days} had observed zero stock.</p>
      {row.observations && <details><summary>Recent sales observations</summary>
        <Bars title="Observed units sold on days with data" points={row.observations.filter(item => item.sold !== null)
          .map(item => ({ label: item.date.slice(5), value: Number(item.sold) }))} format={number} />
        <Table columns={["UTC date", "Units sold", "Realized unit price", "Usable for demand fit"]}
          empty="No observed sales." records={row.observations.map(item => ({ id: item.date,
            cells: [item.date, num(item.sold), item.observed_unit_minor === null ? "Unavailable" : money(item.observed_unit_minor),
              item.demand_usable ? "Yes" : "No"] }))} />
      </details>}
      <h3>Demand forecast</h3>
      <label>Forecast horizon<select value={horizon} onChange={event => setHorizon(event.target.value)}>
        <option value="7">7 days</option><option value="14">14 days</option><option value="30">30 days</option>
      </select></label>
      {points ? <>
        <p>{method(forecast.method)} · {forecast.state === "fallback" ? "Limited-history fallback" : "Selected on chronological validation"}.
          {" "}Expected daily units from {row.forecast_start} (UTC).</p>
        <Bars title="Forecast daily demand (units)" points={points} format={number} />
        {forecast.selection_mae != null && <p>Validation MAE {number(forecast.selection_mae)} units per day.</p>}
      </> : <p>{forecast.reason}</p>}
      <h3>Chronological holdout comparison</h3>
      {forecast.validation_dates?.length === 2 && <p>Validation {forecast.validation_dates.join(" through ")} (UTC).</p>}
      {forecast.holdout_dates?.length === 2 && <p>Holdout {forecast.holdout_dates.join(" through ")} (UTC).</p>}
      <Table columns={["Method", "Origins", "Target-day errors", "MAE (units)", "RMSE (units)", "WAPE"]}
        records={Object.entries(forecast.holdout ?? {}).map(([label, score]) => ({ id: label,
          cells: [method(label), score.origins, score.samples, number(score.mae), number(score.rmse), percent(score.wape)] }))}
        empty="No comparable holdout scores were available for this horizon." />
    </article>
    <article><h2>Three-day stockout risk</h2>
      <p>{risk.level === "unavailable" ? "Unavailable" : risk.level.toUpperCase()} · {method(risk.method)}</p>
      <p>{risk.explanation} {risk.score !== null && <>Score {number(risk.score)} on a 0–1 scale.</>}</p>
      <p>Training outcomes {risk.train.samples}, with {risk.train.positives} positives ({percent(risk.train.prevalence)}).
        {" "}Holdout outcomes {risk.holdout.samples}, with {risk.holdout.positives} positives ({percent(risk.holdout.prevalence)}).</p>
      {risk.method === "balanced_logistic" && <dl>
        <div><dt>Precision</dt><dd>{percent(risk.holdout.precision)}</dd></div>
        <div><dt>Recall</dt><dd>{percent(risk.holdout.recall)}</dd></div>
        <div><dt>F1</dt><dd>{percent(risk.holdout.f1)}</dd></div>
        <div><dt>Average precision</dt><dd>{percent(risk.holdout.average_precision)}</dd></div>
        <div><dt>Balanced accuracy</dt><dd>{percent(risk.holdout.balanced_accuracy)}</dd></div>
      </dl>}
    </article>
    <article><h2>Reorder recommendation</h2>
      {stale && <p className="bi-notice">Stale recommendation. Publish and train again before relying on these quantities.</p>}
      {advice ? <>
        <dl className="bi-cards">
          <div><dt>Suggested units</dt><dd>{advice.quantity}</dd></div>
          <div><dt>Estimated procurement cost</dt><dd>{money(advice.estimated_minor)}</dd></div>
          <div><dt>Estimated cover (days)</dt><dd>{num(advice.coverage_days)}</dd></div>
          <div><dt>Urgency</dt><dd>{advice.urgency}</dd></div>
        </dl>
        <p>{advice.stock} units in the training snapshot · {advice.lead_days} lead days · {advice.safety_days} safety days · {method(advice.method)}.</p>
        <p>{advice.explanation}</p>
        {advice.inbound !== undefined && <p>{advice.inbound === null ? "Confirmed inbound procurement is unavailable in Master."
          : advice.inbound + " units on open internal purchase orders are deducted from the recommendation."}</p>}
      </> : <p>No forecast covers the configured lead time and safety period.</p>}
      {row.excess && <><h3>Excess stock review</h3>
        <p>{row.excess.state === "unavailable" ? "A qualified 30-day forecast is required." :
          row.excess.state === "review" ? "Review stock coverage. The forecast is zero or coverage exceeds 60 days." :
          "Stock does not meet the excess review rule."}</p>
        <p>Estimated cover {num(row.excess.coverage_days)} days. Days since a recorded receipt or opening balance {num(row.excess.days_since_receipt)}.</p>
      </>}
    </article>
    <article><h2>Revenue anomaly observations</h2>
      <p>Statistical flags for review. Compare each complete day with earlier occurrences of the same weekday.</p>
      <Table columns={["Date", "Observed", "Baseline", "Expected range", "Deviation", "Earlier weekdays"]}
        records={observations.map(item => ({ id: item.date, cells: [
          item.date, money(item.observed_minor), money(item.baseline_minor),
          money(item.lower_minor) + " to " + money(item.upper_minor), money(item.deviation_minor), item.baseline_samples,
        ] }))}
        empty={row.anomalies.state === "insufficient" ? "Insufficient comparable days." :
          "No anomaly flags across " + row.anomalies.days_compared + " comparable days."} />
    </article>
  </>;
}

export function Predictive({ owner, network = false }: { owner: boolean; network?: boolean }) {
  const [store, setStore] = useState("");
  const [product, setProduct] = useState("");
  const [selected, setSelected] = useState("");
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState("");
  const [running, setRunning] = useState(false);
  const [options, setOptions] = useState<Pick<PredictionReport, "stores" | "products">>();
  const load = useData<PredictionReport>("/predictive?" + new URLSearchParams([
    ...(store ? [["store", store]] : []), ...(product ? [["product", product]] : []),
  ]), version);
  const report = load.data;
  const state = report?.latest?.state;
  useEffect(() => {
    if (state === "ready" || state === "failed") setRunning(false);
    if ((!running && state !== "running") || load.error) return;
    const timer = window.setTimeout(() => setVersion(v => v + 1), 1200);
    return () => window.clearTimeout(timer);
  }, [running, state, version, load.error]);
  const refresh = () => {
    if (report) setOptions({ stores: report.stores, products: report.products });
    setVersion(v => v + 1);
  };
  const choices = report ?? options;
  const detail = report?.series.find(row => key(row) === selected) ?? report?.series[0];
  return <>
    <h1>Predictive Intelligence</h1>
    <article>
      <h2>Source and model status</h2>
      <p>Forecasts and recommendations are advisory.</p>
      {network && <p>Training covers the synchronized facts in the last warehouse publication. Offline Store events may arrive later.</p>}
      <div className="bi-filters">
        <label>Store<select name="prediction-store" value={store} onChange={event => {
          refresh(); setStore(event.target.value); setProduct(""); setSelected("");
        }}><option value="">All accessible stores</option>
          {choices?.stores.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Product<select value={product} onChange={event => {
          refresh(); setProduct(event.target.value); setSelected("");
        }}><option value="">All modeled products</option>
          {choices?.products.map(item => <option key={item.id} value={item.id}>{item.name} ({item.sku})</option>)}</select></label>
      </div>
      <div className="actions">
        <button onClick={refresh}>Reload predictions</button>
        {owner && <>
          {!network && <Form submit="Load predictive demo" onSave={async () => {
            const result = await api<{ created: boolean }>("/predictive/demo", "POST", undefined, 30000);
            setNotice(result.created ? "Predictive demo loaded. Publish the warehouse before training." : "Predictive demo is already present.");
            refresh();
          }} />}
          <Form submit="Publish predictive source" onSave={async () => {
            await api("/data/warehouse/publish", "POST", undefined, 30000);
            setNotice("Warehouse publication checked."); refresh();
          }} />
        </>}
      </div>
      {owner && !running && state !== "running" && <Form submit="Train models" onSave={async data => {
        const result = await api<{ state: string; reused: boolean }>("/predictive/train", "POST", {
          lead_days: Number(value(data, "lead")), safety_days: Number(value(data, "safety")),
        });
        setNotice(result.reused ? "Reused the existing model for this publication and settings." : "Training queued.");
        setRunning(result.state === "running"); refresh();
      }}>
        <div className="bi-filters">
          <label>Assumed lead time (days)<input type="number" name="lead" min="1" max="30" defaultValue="5" required /></label>
          <label>Safety stock (extra demand days)<input type="number" name="safety" min="0" max="29" defaultValue="2" required /></label>
        </div>
      </Form>}
      {notice && <p role="status">{notice}</p>}
      <DataState load={load}>{data => <>
        <p>Current warehouse publication {datetime(data.published_at)}.</p>
        {data.latest?.state === "running" && <p role="status">Training is running.</p>}
        {data.latest?.error && <p role="alert">{data.latest.error}</p>}
        {data.pending && <p className="bi-notice">Publish pending warehouse changes before starting a new run.</p>}
        {data.source_aged && <p className="bi-notice">The source publication predates this UTC day.</p>}
        {data.model ? <>
          <p>Model version {data.model.id.slice(0, 12)} · trained {stamp(data.model.finished_at)}.
            {" "}Training source {datetime(data.model.published_at)}.</p>
          {data.stale && <p className="bi-notice">The active model is stale.</p>}
          {Boolean(data.model.limited) && <p>Training is capped at the 16 busiest store-product pairs.</p>}
        </> : <p>No trained model is available. An owner can publish data and start a training run.</p>}
      </>}</DataState>
    </article>
    {report?.model && <article><h2>Stockout risk rankings</h2>
      <Table columns={["Store", "Product", "Risk", "Method", "Suggested units"]}
        empty="No modeled series matches the current scope and filters." records={report.series.map(row => ({
          id: key(row), cells: [row.store,
            <button onClick={() => setSelected(key(row))} aria-label={"View predictions for " + row.product + " at " + row.store}>{row.product}</button>,
            row.risk.level, method(row.risk.method), row.advice?.quantity ?? "Unavailable"],
        }))} />
    </article>}
    {detail && <SeriesDetail key={key(detail)} row={detail} stale={Boolean(report?.stale)} />}
  </>;
}
