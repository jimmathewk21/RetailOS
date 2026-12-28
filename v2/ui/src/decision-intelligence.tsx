import { useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import { DataState, money, Table, useData, value } from "./retail-shared";

const path = "/decisions/intelligence";
const kinds = {
  replenishment: "Replenishment review", stockout: "Stockout warning", excess: "Excess inventory",
  demand_change: "Demand change", anomaly: "Revenue anomaly",
};
const modes = { advisory: "Advisory", human: "Human approval", autonomous: "Bounded autonomy" };
const severities = ["", "Low", "Medium", "High"];
const time = (seconds: number) => new Date(seconds * 1000).toLocaleString();
type Policy = {
  mode: keyof typeof modes; scheduled: boolean; enabled: boolean; dry_run: boolean; emergency_stop: boolean;
  interval_seconds: number; max_per_day: number; cooldown_minutes: number; max_age_hours: number;
  expires_hours: number; min_quality: "qualified" | "limited"; store_ids: string[]; allowed_kinds: string[];
};
type Evidence = {
  summary: string; synthetic: boolean; cutoff: string; source_published_at: string;
  quantity?: number; estimated_minor?: number; stock?: number; threshold?: number; inbound?: number | null;
  coverage_days?: number | null; prior_daily_units?: number; latest_daily_units?: number;
  observed_minor?: number; baseline_minor?: number; lower_minor?: number; upper_minor?: number; date?: string;
};
type Decision = {
  id: string; kind: keyof typeof kinds; store: string; product: string; status: string;
  run_id: string; rule_version: number; policy_version: number; severity: number; quality: string;
  created_at: number; expires_at: number; blocked_reason?: string | null; evidence: Evidence;
};
type Report = {
  decisions: Decision[]; mode: keyof typeof modes; policy: Policy | null; version: number | null; stopped: boolean;
  stores: { id: string; name: string; active: number }[];
  latest: { outcome: string; result: string | null; started_at: number } | null;
};
type Detail = {
  history: { status: string; reason: string; recorded_at: number; username: string }[];
  receipt: { id: string; created_at: number; dismissed_at: number | null; mode: string; policy_version: number } | null;
};

function PolicyForm({ policy, stores, run }: { policy: Policy; stores: Report["stores"]; run: (route: string, method: string, data?: object) => Promise<void> }) {
  const quantities = [
    ["interval_seconds", "Evaluation interval (seconds)", 30, 86400],
    ["max_per_day", "Maximum autonomous tasks per UTC day", 1, 25],
    ["cooldown_minutes", "Store cooldown (minutes)", 5, 1440],
    ["max_age_hours", "Maximum publication age (hours)", 1, 48],
    ["expires_hours", "Decision expiry (hours)", 1, 48],
  ] as const;
  return <Form submit="Save intelligence policy" onSave={async data => {
    await run("/policy", "PUT", Object.fromEntries([
      ["mode", value(data, "mode")], ["min_quality", value(data, "quality")],
      ["store_ids", data.getAll("storeIds")], ["allowed_kinds", data.getAll("kinds")],
      ...quantities.map(([field]) => [field, Number(value(data, field))]),
      ...["scheduled", "enabled", "dry_run", "emergency_stop"].map(field => [field, data.has(field)]),
    ]));
  }}>
    <div className="bi-filters">
      <label>Decision mode<select name="mode" defaultValue={policy.mode}>
        {Object.entries(modes).map(([key, name]) => <option value={key} key={key}>{name}</option>)}
      </select></label>
      <label>Minimum autonomy evidence<select name="quality" defaultValue={policy.min_quality}>
        <option value="qualified">Qualified</option><option value="limited">Limited or qualified</option>
      </select></label>
      {quantities.map(([field, label, min, max]) => <label key={field}>{label}
        <input name={field} type="number" defaultValue={policy[field]} min={min} max={max} required />
      </label>)}
    </div>
    <div className="bi-filters">
      <label>Authorized Stores<select name="storeIds" multiple defaultValue={policy.store_ids}>
        {stores.filter(store => store.active).map(store => <option value={store.id} key={store.id}>{store.name}</option>)}
      </select></label>
      <label>Allowed review task types<select name="kinds" multiple defaultValue={policy.allowed_kinds}>
        {Object.entries(kinds).map(([key, name]) => <option value={key} key={key}>{name}</option>)}
      </select></label>
    </div>
    <label className="check"><input type="checkbox" name="scheduled" defaultChecked={policy.scheduled} />Run periodic evaluation</label>
    <label className="check"><input type="checkbox" name="enabled" defaultChecked={policy.enabled} />Enable autonomous review tasks</label>
    <label className="check"><input type="checkbox" name="dry_run" defaultChecked={policy.dry_run} />Dry run</label>
    <label className="check"><input type="checkbox" name="emergency_stop" defaultChecked={policy.emergency_stop} />Emergency stop active</label>
  </Form>;
}

function DecisionEvidence({ entry }: { entry: Decision }) {
  const e = entry.evidence;
  return <>
    <p>{e.summary}</p>
    {entry.blocked_reason && <p className="bi-notice">{entry.blocked_reason}</p>}
    {e.synthetic && <p className="bi-notice">Synthetic evidence. Review tasks are disabled for this decision.</p>}
    <p>Model {entry.run_id.slice(0, 12)} · Rule {entry.rule_version} · Policy {entry.policy_version}</p>
    <p>Cutoff {e.cutoff} UTC · Published {new Date(e.source_published_at).toLocaleString()} · Expires {time(entry.expires_at)}</p>
    <dl>
      {e.stock !== undefined && <div><dt>On hand</dt><dd>{e.stock}</dd></div>}
      {e.threshold !== undefined && <div><dt>Low stock threshold</dt><dd>{e.threshold}</dd></div>}
      {e.quantity !== undefined && <div><dt>Suggested order</dt><dd>{e.quantity} units · {money(e.estimated_minor ?? 0)}</dd></div>}
      {e.inbound !== undefined && <div><dt>Inbound</dt><dd>{e.inbound ?? "Unavailable"}</dd></div>}
      {e.coverage_days !== undefined && <div><dt>Stock cover in days</dt><dd>{e.coverage_days ?? "Unavailable"}</dd></div>}
      {e.observed_minor !== undefined && <div><dt>Revenue on {e.date}</dt><dd>{money(e.observed_minor)} · range {money(e.lower_minor ?? 0)} to {money(e.upper_minor ?? 0)}</dd></div>}
      {e.latest_daily_units !== undefined && <div><dt>Daily units sold</dt><dd>{e.prior_daily_units} prior · {e.latest_daily_units} recent</dd></div>}
    </dl>
    <p>Proposed action · Create an internal review task.</p>
  </>;
}

export function IntelligencePanel({ manager }: { manager: boolean }) {
  const [store, setStore] = useState("");
  const [severity, setSeverity] = useState(0);
  const [selected, setSelected] = useState("");
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState("");
  const load = useData<Report>(path + (store ? "?store=" + store : ""), version);
  const detail = useData<Detail>(selected ? path + "/" + selected : null, version);
  const run = async (route: string, method: string, data?: object) => {
    setNotice("");
    const result = await api<{ intelligence?: Record<string, number> }>(path + route, method, data);
    setNotice(result.intelligence ? Object.entries(result.intelligence).map(([key, amount]) => key.replaceAll("_", " ") + " " + amount).join(" · ")
      : route === "/stop" ? "Emergency stop applied." : "Decision workspace updated.");
    setVersion(v => v + 1);
  };
  const current = load.data?.decisions.find(item => item.id === selected);
  return <div className="operations-workspace">
    <article><h2>Decision intelligence</h2>
      <DataState load={load}>{report => <>
        <p>{modes[report.mode]}{report.stopped && " · Emergency stop active"}</p>
        <div className="bi-filters">
          <label>Decision Store<select value={store} onChange={event => { setStore(event.target.value); setSelected(""); }}>
            <option value="">All accessible Stores</option>{report.stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></label>
          <label>Severity<select value={severity} onChange={event => setSeverity(Number(event.target.value))}>
            <option value={0}>All severities</option>{severities.slice(1).map((name, index) => <option value={index + 1} key={name}>{name}</option>)}
          </select></label>
        </div>
        <Table columns={["Decision", "Store", "Severity", "Evidence", "Status"]} empty="No decisions in the selected scope. Publish and train before evaluating."
          records={report.decisions.filter(row => !severity || row.severity === severity).map(row => ({ id: row.id, cells: [
            <button className="button-secondary" onClick={() => setSelected(row.id)}>{kinds[row.kind]} · {row.product}</button>,
            row.store, severities[row.severity], row.quality + (row.evidence.synthetic ? " · Synthetic" : ""),
            row.status !== "executed" && row.expires_at * 1000 <= Date.now() &&
              ["pending", "recommended", "approved", "failed"].includes(row.status) ? "expired" : row.status,
          ] }))} />
      </>}</DataState>
      {notice && <p role="status">{notice}</p>}
    </article>
    {current && <article><h2>{kinds[current.kind]} · {current.store}</h2>
      <DecisionEvidence entry={current} />
      <DataState load={detail}>{record => <>
        {record.receipt && <p className="wrap-id">Review task {record.receipt.id} · {record.receipt.mode} · {time(record.receipt.created_at)}
          {record.receipt.dismissed_at && " · Dismissed"}</p>}
        <Table columns={["State", "Action", "Actor", "When"]} empty="No review activity."
          records={record.history.map((row, index) => ({ id: String(index), cells: [
            row.status, row.reason, row.username, time(row.recorded_at),
          ] }))} />
        {manager && (!current.evidence.synthetic || record.receipt) && <div className="bi-filters">
          {(record.receipt ? record.receipt.dismissed_at ? [] : ["dismiss"]
            : ["recommended", "pending"].includes(current.status) ? load.data?.mode === "human" ? ["approve", "reject"] : ["reject"]
            : ["approved", "failed"].includes(current.status) ? ["execute", "cancel"] : []).map(action =>
            <Form key={action} submit={action === "execute" ? "Create approved review task" : action + " decision"}
              onSave={data => run("/" + current.id + "/" + action, "POST", { reason: value(data, "reason") })}>
              <label>Reason<input name="reason" required maxLength={100} /></label>
            </Form>)}
        </div>}
      </>}</DataState>
    </article>}
    {load.data?.policy && <article><h2>Review task policy</h2>
      <p>Autonomous execution can create internal review tasks. Policy {load.data.version} · {load.data.policy.dry_run ? "Dry run" : "Dry run off"}.</p>
      <p>Last evaluation {load.data.latest ? load.data.latest.outcome + " · " + time(load.data.latest.started_at) : "None"}.</p>
      {load.data.latest?.outcome === "failed" && <p role="alert">{load.data.latest.result}</p>}
      <div className="actions">
        <Form submit="Evaluate intelligence now" onSave={() => run("/evaluate", "POST")} />
        <Form submit="Emergency stop" onSave={() => run("/stop", "POST")} />
      </div>
      <PolicyForm key={load.data.version} policy={load.data.policy} stores={load.data.stores} run={run} />
    </article>}
  </div>;
}
