import { useState } from "react";
import { Form } from "./accounts";
import { IntelligencePanel } from "./decision-intelligence";
import { api } from "./api";
import { DataState, money, Pager, Table, useData, value } from "./retail-shared";

type Policy = { cost_threshold_minor: number; max_quantity: number; expires_hours: number; max_age_hours: number;
  source_reserve: number; enabled: number; interval_seconds: number };
type Supplier = { id: string; code: string; name: string; active: number };
type Proposal = { id: string; kind: string; status: string; product: string; store: string; source_store: string | null;
  quantity: number; unit_minor: number; priority: number; expires_at: number };
type ReceiptResult = { purchase_id?: string; quantity: number; total_minor?: number; inventory_delta?: number;
  movements?: { store_id: string; movement_id: string; event_id: string; delta: number; balance_after: number }[] };
type DecisionDetail = Proposal & {
  justification: string; created_at: number; recommendation_id: string; source_store_id: string | null;
  validation: string | null; evidence: { model: { run_id: string; algorithm: number; published_at: string; finished_at: string };
    state: { stock: number; inbound: number; source_stock: number | null; source_threshold: number | null };
    advice: { target_units: number; coverage_days: number | null; lead_days: number; safety_days: number; method: string; forecast_state: string };
    risk_method: string; risk_level: string; policy: Policy; age_hours: number; synthetic: boolean; usable_days: number };
  history: { id: string; status: string; reason: string; username: string; recorded_at: number }[];
  attempts: { id: string; outcome: string; reason: string; username: string; recorded_at: number }[];
  receipt: { id: string; result: ReceiptResult; username: string; recorded_at: number } | null;
};
type Purchase = { id: string; store: string; supplier: string; product: string; status: string; quantity: number;
  unit_minor: number; created_at: number };
type PurchaseDetail = Purchase & { history: { id: string; status: string; username: string; reason: string; recorded_at: number;
  result: { movement_id: string; event_id: string; balance_after: number; total_minor: number } | null }[] };
type Notice = { id: string; kind: string; store: string; title: string; body: string; recorded_at: number; read: number };
type Workspace = { decisions: Proposal[]; stores: { id: string; name: string; code: string }[]; suppliers: Supplier[];
  recommendations: { id: string; store_id: string; store: string; product: string; stock: number; inbound: number; quantity: number }[];
  policy: Policy };
type Automation = { policy: Policy; latest: { outcome: string; result: string | null; started_at: number } | null;
  last_success: { finished_at: number } | null };

const path = "/decisions";
const when = (epoch: number) => new Date(epoch * 1000).toLocaleString();
const title = (kind: string) => kind === "transfer" ? "Internal transfer" : "Replenishment";
const statuses = ["pending", "approved", "rejected", "expired", "executed", "failed", "superseded", "cancelled"];
type Action = (operation: () => Promise<unknown>, message: string) => Promise<void>;

function DecisionReview({ info, label, owner, manager, action }: {
  info: DecisionDetail; label?: Proposal; owner: boolean; manager: boolean; action: Action;
}) {
  const e = info.evidence;
  const allowed = manager && (!info.source_store_id || owner);
  const reviewBase = `${path}/proposals/${info.id}/`;
  return <article><h2>Decision details</h2>
    {e.synthetic && <p className="bi-notice">Synthetic model and recommendation</p>}
    <dl><div><dt>Decision</dt><dd>{info.id}</dd></div>
      <div><dt>Proposal</dt><dd>{title(info.kind)} · {label?.product ?? "Recorded product"} · {info.quantity} units</dd></div>
      <div><dt>Store</dt><dd>{label?.source_store ? label.source_store + " → " : ""}{label?.store ?? "Recorded store"}</dd></div>
      <div><dt>Status and priority score</dt><dd>{info.status} · {info.priority}/100</dd></div>
      <div><dt>Created and expires</dt><dd>{when(info.created_at)} · {when(info.expires_at)}</dd></div>
      <div><dt>Recommendation</dt><dd>{info.recommendation_id}</dd></div>
      <div><dt>{info.kind === "transfer" ? "Frozen stock value" : "Estimated procurement cost"}</dt>
        <dd>{money(info.quantity * info.unit_minor)} ({money(info.unit_minor)} per unit)</dd></div>
      <div><dt>Model and source</dt><dd>{e.model.run_id.slice(0, 12)} v{e.model.algorithm} · {e.model.finished_at} UTC · {e.model.published_at}</dd></div>
    </dl>
    <p>{info.justification}</p>
    <p>{e.advice.method.replaceAll("_", " ")} · {e.advice.forecast_state} demand evidence · {e.advice.target_units} target units.
      {" "}{e.state.stock} on hand, {e.state.inbound} already inbound and {e.advice.coverage_days ?? "unavailable"} days of estimated cover.</p>
    <p>{e.advice.lead_days} assumed lead days and {e.advice.safety_days} safety days.
      {" "}{e.risk_level} risk from {e.risk_method.replaceAll("_", " ")}. {e.usable_days} usable demand days.</p>
    <p>Policy at proposal time allowed up to {e.policy.max_quantity} units, {e.policy.expires_hours} hours to review and {e.policy.max_age_hours} hours of source age.
      {" "}Cost review threshold {money(e.policy.cost_threshold_minor)}. Every execution requires approval.</p>
    {e.state.source_stock != null && <p>Source held {e.state.source_stock} units before the transfer.
      {" "}The source reserve was {Math.max(e.policy.source_reserve, e.state.source_threshold ?? 0)} units.</p>}
    {info.validation && <p role="alert">{info.validation}</p>}
    {!info.validation && ["pending", "approved", "failed"].includes(info.status) && <p>Current validation passed.</p>}
    {allowed && info.status === "pending" && <>
      <Form key={info.id + "-approve"} submit="Approve proposal" onSave={async data =>
        action(() => api(reviewBase + "approve", "POST", { reason: value(data, "reason") }), "Proposal approved.")}>
        <label>Approval reason<input name="reason" maxLength={100} required /></label>
      </Form>
      <Form key={info.id + "-reject"} submit="Reject proposal" onSave={async data =>
        action(() => api(reviewBase + "reject", "POST", { reason: value(data, "reason") }), "Proposal rejected.")}>
        <label>Rejection reason<input name="reason" maxLength={100} required /></label>
      </Form>
    </>}
    {allowed && (info.status === "approved" || info.status === "failed") && <Form key={info.id + "-execute"}
      submit="Execute approved decision" onSave={async () =>
        action(() => api(`${path}/execute/${info.id}`, "POST", { confirm: true }), "Execution receipt recorded.")}>
      <label className="check"><input type="checkbox" name="execute-confirm" required />
        {info.kind === "transfer" ? "Confirm immediate bookkeeping transfer." : "Confirm creation of an internal purchase order."}</label>
    </Form>}
    {allowed && ["pending", "approved", "failed"].includes(info.status) && <Form key={info.id + "-cancel"}
      submit="Cancel proposal" onSave={async data =>
        action(() => api(reviewBase + "cancel", "POST", { reason: value(data, "reason") }), "Proposal cancelled.")}>
      <label>Cancellation reason<input name="reason" maxLength={100} required /></label>
    </Form>}
    {info.receipt && <><h3>Execution receipt</h3>
      <p className="wrap-id">{info.receipt.id} · {info.receipt.username} · {when(info.receipt.recorded_at)}</p>
      {info.receipt.result.purchase_id && <p>Internal purchase order {info.receipt.result.purchase_id}.
        {" "}Inventory change {info.receipt.result.inventory_delta} units.</p>}
      <Table columns={["Movement", "Publication event", "Change", "Balance after"]}
        empty={info.receipt.result.purchase_id ? "Ledger entries follow confirmed goods receipt." : "No inventory movements."}
        records={(info.receipt.result.movements ?? []).map(row => ({ id: row.movement_id,
          cells: [row.movement_id, row.event_id, row.delta, row.balance_after] }))} />
    </>}
    <h3>Decision history</h3>
    <Table columns={["Status", "Actor", "When", "Reason"]} empty="No recorded history."
      records={info.history.map(row => ({ id: row.id, cells: [row.status, row.username, when(row.recorded_at), row.reason] }))} />
    <h3>Execution attempts</h3>
    <Table columns={["Outcome", "Actor", "When", "Reason"]} empty="No execution attempts."
      records={info.attempts.map(row => ({ id: row.id, cells: [row.outcome, row.username, when(row.recorded_at), row.reason] }))} />
  </article>;
}

function NewProposal({ data, owner, action, select }: { data: Workspace; owner: boolean; action: Action; select: (id: string) => void }) {
  const [kind, setKind] = useState("replenishment");
  const [recommendation, setRecommendation] = useState("");
  const selected = data.recommendations.find(row => row.id === recommendation);
  return <article><h2>Create a proposal</h2>
    {!data.recommendations.length ? <p>No eligible recommendations. Publish and train in AI to refresh the inputs.</p>
      : <Form submit="Create proposal" onSave={async form => action(async () => {
        const result = await api<{ id: string }>(path, "POST", {
          recommendation_id: recommendation, kind,
          supplier_id: kind === "replenishment" ? value(form, "supplier") : null,
          source_store_id: kind === "transfer" ? value(form, "source-store") : null,
          justification: value(form, "justification"),
        });
        select(result.id);
      }, "Proposal saved for review.")}>
        <label>Recommendation<select name="recommendation" value={recommendation}
          onChange={event => setRecommendation(event.target.value)} required><option value="">Choose a recommendation</option>
          {data.recommendations.map(row => <option key={row.id} value={row.id}>{row.store} · {row.product} · up to {row.quantity} units</option>)}
        </select></label>
        {selected && <p>{selected.stock} on hand · {selected.inbound} already inbound</p>}
        <label>Action<select name="proposal-kind" value={kind} onChange={event => setKind(event.target.value)}>
          <option value="replenishment">Replenishment</option>{owner && <option value="transfer">Immediate internal transfer</option>}
        </select></label>
        {kind === "replenishment" ? <label>Supplier<select name="supplier" required defaultValue=""><option value="">Choose a supplier</option>
          {data.suppliers.filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          : <label>Source store<select name="source-store" required defaultValue=""><option value="">Choose source store</option>
            {data.stores.filter(s => s.id !== selected?.store_id).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></label>}
        <label>Justification<input name="justification" maxLength={100} required /></label>
      </Form>}
  </article>;
}

function PurchaseOrders({ version, manager, action }: { version: number; manager: boolean; action: Action }) {
  const [selected, setSelected] = useState("");
  const orders = useData<Purchase[]>(path + "/purchases", version);
  const detail = useData<PurchaseDetail>(selected ? path + "/purchases/" + selected : null, version);
  return <>
    <article><h2>Purchase orders</h2><p>Orders are internal records. Suppliers receive no messages.</p>
      <DataState load={orders}>{items => <Table columns={["Order", "Store", "Supplier", "Product", "Units", "Total", "Status"]}
        empty="No purchase orders in your scope." records={items.map(row => ({ id: row.id, cells: [
          <button onClick={() => setSelected(row.id)} aria-label={"View purchase " + row.id}>{row.id.slice(0, 8)}</button>,
          row.store, row.supplier, row.product, row.quantity, money(row.quantity * row.unit_minor), row.status,
        ] }))} />}</DataState>
    </article>
    {selected && <article><h2>Purchase details</h2>
      <DataState load={detail}>{po => <>
        <p className="wrap-id">{po.id}</p><p>{po.quantity} units · {money(po.quantity * po.unit_minor)} · {po.status}</p>
        {manager && po.status === "open" && <>
          <Form key={po.id + "-receive"} submit="Receive purchased goods" onSave={async data =>
            action(() => api(`${path}/purchases/${po.id}/receive`, "POST", { confirm: true,
              quantity: Number(value(data, "quantity")), reference: value(data, "reference") }), "Goods receipt recorded.")}>
            <label>Whole-order quantity<input name="quantity" type="number" min="1" max={po.quantity} required defaultValue={po.quantity} /></label>
            <label>Receiving reference<input name="reference" required maxLength={100} /></label>
            <label className="check"><input type="checkbox" name="receive-confirm" required />I confirm these goods were received.</label>
          </Form>
          <Form key={po.id + "-cancel"} submit="Cancel unreceived order" onSave={async data =>
            action(() => api(`${path}/purchases/${po.id}/cancel`, "POST", { confirm: true, reason: value(data, "reason") }),
              "Purchase order cancelled.")}>
            <label>Cancellation reason<input name="reason" required maxLength={100} /></label>
            <label className="check"><input type="checkbox" required />Confirm cancellation.</label>
          </Form>
        </>}
        <Table columns={["Status", "Actor", "When", "Reason", "Inventory receipt"]} empty="No recorded history."
          records={po.history.map(item => ({ id: item.id, cells: [item.status, item.username, when(item.recorded_at),
            item.reason, item.result ? `Balance ${item.result.balance_after} · ${item.result.movement_id} · event ${item.result.event_id}` : "—",
          ] }))} />
      </>}</DataState>
    </article>}
  </>;
}

function Suppliers({ data, action }: { data: Workspace; action: Action }) {
  const [selected, setSelected] = useState("");
  const current = data.suppliers.find(row => row.id === selected);
  return <article><h2>Suppliers</h2>
    <label>Supplier record<select value={selected} onChange={event => setSelected(event.target.value)}>
      <option value="">New supplier</option>
      {data.suppliers.map(s => <option key={s.id} value={s.id}>{s.code} · {s.name} {s.active ? "" : "· inactive"}</option>)}
    </select></label>
    <Form key={selected} submit={current ? "Save supplier" : "Create supplier"} onSave={async data => action(async () => {
      const result = await api<{ id: string }>(path + "/suppliers" + (current ? "/" + current.id : ""),
        current ? "PUT" : "POST", { code: value(data, "code"), name: value(data, "name"), active: data.has("active") });
      setSelected(result.id);
    }, "Supplier saved.")}>
      <label>Supplier code<input name="code" maxLength={32} required defaultValue={current?.code} /></label>
      <label>Supplier name<input name="name" maxLength={100} required defaultValue={current?.name} /></label>
      <label className="check"><input name="active" type="checkbox" defaultChecked={current ? Boolean(current.active) : true} />Active supplier</label>
    </Form>
  </article>;
}

function AutomationPanel({ version, action }: { version: number; action: Action }) {
  const load = useData<Automation>(path + "/automation", version);
  return <article><h2>Automation and policy</h2>
    <p>Automation reviews published recommendations and generates proposals or notifications. Execution always requires a separate human action.</p>
    <DataState load={load}>{info => <>
      <p>Last run {info.latest ? `${info.latest.outcome} · ${when(info.latest.started_at)}` : "None"}.
        {" "}Last success {info.last_success ? when(info.last_success.finished_at) : "None"}.</p>
      {info.latest?.result && <p>{info.latest.result}</p>}
      <Form key={JSON.stringify(info.policy)} submit="Save policy" onSave={async data => action(() => api(path + "/automation", "PUT", {
        enabled: data.has("enabled"), interval_seconds: Number(value(data, "interval")),
        max_quantity: Number(value(data, "maximum")), cost_threshold_minor: Number(value(data, "cost")),
        expires_hours: Number(value(data, "expiry")), max_age_hours: Number(value(data, "age")),
        source_reserve: Number(value(data, "reserve")),
      }), "Decision policy saved.")}>
        <label className="check"><input type="checkbox" name="enabled" defaultChecked={Boolean(info.policy.enabled)} />Enable scheduled review</label>
        <div className="bi-filters">
          <label>Interval (seconds)<input name="interval" type="number" min={30} max={86400} required defaultValue={info.policy.interval_seconds} /></label>
          <label>Quantity limit<input name="maximum" type="number" min={1} max={1000000} required defaultValue={info.policy.max_quantity} /></label>
          <label>Cost threshold (paise)<input name="cost" type="number" min={0} max={100000000000000} required defaultValue={info.policy.cost_threshold_minor} /></label>
          <label>Proposal expiry (hours)<input name="expiry" type="number" min={1} max={168} required defaultValue={info.policy.expires_hours} /></label>
          <label>Maximum data age (hours)<input name="age" type="number" min={1} max={168} required defaultValue={info.policy.max_age_hours} /></label>
          <label>Source reserve (units)<input name="reserve" type="number" min={0} max={1000000000} required defaultValue={info.policy.source_reserve} /></label>
        </div>
      </Form>
    </>}</DataState>
    <Form submit="Evaluate recommendations now" onSave={async () =>
      action(() => api(path + "/automation/evaluate", "POST"), "Decision evaluation completed.")} />
  </article>;
}

export function Decisions({ owner, manager, network = false }: { owner: boolean; manager: boolean; network?: boolean }) {
  return network ? <><h1>Decision Centre</h1><IntelligencePanel manager={manager} /></> : <StandaloneDecisions owner={owner} manager={manager} />;
}

function StandaloneDecisions({ owner, manager }: { owner: boolean; manager: boolean }) {
  const [tab, setTab] = useState("Proposals");
  const [selected, setSelected] = useState("");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [feedback, setFeedback] = useState<{ message: string; error: boolean }>();
  const query = new URLSearchParams({ offset: String(offset), ...(status ? { status } : {}), ...(priority ? { priority } : {}) });
  const load = useData<Workspace>(tab === "Proposals" || tab === "Suppliers" ? path + "?" + query : null, version);
  const detail = useData<DecisionDetail>(selected && tab === "Proposals" ? `${path}/proposals/${selected}` : null, version);
  const messages = useData<Notice[]>(tab === "Notifications" ? path + "/notifications" : null, version);
  const action: Action = async (operation, message) => {
    try {
      await operation();
      setFeedback({ message, error: false });
    } catch (error) {
      setFeedback({ message: error instanceof Error ? error.message : "The action failed.", error: true });
    } finally { setVersion(v => v + 1); }
  };
  return <>
    <h1>Decision Centre</h1>
    <nav className="bi-tabs" aria-label="Decision Centre sections">
      {["Proposals", "Purchase orders", "Notifications", "Intelligence", ...(owner ? ["Suppliers", "Automation"] : [])].map(name =>
        <button key={name} aria-current={tab === name ? "page" : undefined} onClick={() => { setTab(name); setFeedback(undefined); }}>{name}</button>)}
      <button onClick={() => setVersion(v => v + 1)}>Refresh decisions</button>
    </nav>
    {feedback && <p role={feedback.error ? "alert" : "status"}>{feedback.message}</p>}
    {tab === "Proposals" && <>
      <article><h2>Decision proposals</h2>
        <div className="filters">
          <label>Status<select value={status} onChange={event => { setStatus(event.target.value); setOffset(0); }}>
            <option value="">All states</option>{statuses.map(item => <option key={item}>{item}</option>)}</select></label>
          <label>Priority<select value={priority} onChange={event => { setPriority(event.target.value); setOffset(0); }}>
            <option value="">All priorities</option><option value="urgent">Urgent (65 and above)</option><option value="normal">Below 65</option></select></label>
        </div>
        <DataState load={load}>{data => <>
          <Table columns={["Proposal", "Location", "Quantity", "Priority", "Status"]} empty="No decision proposals match the filters."
            records={data.decisions.map(row => ({ id: row.id, cells: [
              <button aria-label={"Review decision " + row.id} onClick={() => { setSelected(row.id); setFeedback(undefined); }}>
                {title(row.kind)} · {row.product}</button>,
              row.source_store ? row.source_store + " → " + row.store : row.store, row.quantity, row.priority, row.status,
            ] }))} />
          <Pager offset={offset} count={data.decisions.length} change={setOffset} />
        </>}</DataState>
      </article>
      {selected && <DataState load={detail}>{info => <DecisionReview info={info} label={load.data?.decisions.find(row => row.id === selected)}
        owner={owner} manager={manager} action={action} />}</DataState>}
      {manager && load.data && <NewProposal data={load.data} owner={owner} action={action} select={setSelected} />}
    </>}
    {tab === "Purchase orders" && <PurchaseOrders version={version} manager={manager} action={action} />}
    {tab === "Suppliers" && owner && <DataState load={load}>{data => <Suppliers data={data} action={action} />}</DataState>}
    {tab === "Automation" && owner && <AutomationPanel version={version} action={action} />}
    {tab === "Intelligence" && <IntelligencePanel manager={manager} />}
    {tab === "Notifications" && <article><h2>In-app notifications</h2>
      <DataState load={messages}>{items => <Table columns={["Store", "Notification", "When", "Read"]}
        empty="No notifications in your store scope." records={items.map(item => ({ id: item.id, cells: [
          item.store, <><strong>{item.title}</strong><br />{item.body}</>, when(item.recorded_at),
          item.read ? "Read" : <button onClick={() => action(() => api(`${path}/notifications/${item.id}/read`, "POST"),
            "Notification marked read.")}>Mark read</button>,
        ] }))} />}</DataState>
    </article>}
  </>;
}
