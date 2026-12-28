import { useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import { DataState, Table, useData, value } from "./retail-shared";

const path = "/whatsapp";
const categories = {
  low_stock: "Critical low stock", stockout: "Predicted stockout", approval: "Replenishment approval",
  excess: "Excess inventory review", anomaly: "Sales anomaly review", sync: "Store synchronization failure",
  failure: "Decision execution failure", sample: "Simulation sample",
};
type Category = keyof typeof categories;
type Recipient = {
  user_id: string; suffix: string; revision: string; consent_at: number | null; verified_at: number | null;
  enabled: number; stores: string[]; categories: string[]; preferences: string[]; min_severity: number;
  preferred_severity: number;
};
type Policy = { enabled: number; provider: "simulate" | "twilio"; stopped: number; cooldown: number; daily_limit: number };
type Snapshot = {
  policy: Policy; ready_for_live: boolean | null; recipient: Recipient | null; recipients: Recipient[];
  accounts: { id: string; username: string }[]; stores: { id: string; name: string }[];
  history: { id: string; username: string; store: string; category: Category; provider: string; status: string;
    attempts: number; created_at: number; next_retry: number; reason: string | null; provider_sid: string | null }[];
};
type History = { at: number; status: string; reason: string | null }[];
type Run = (route: string, method: string, data?: object) => Promise<void>;
const time = (at: number) => new Date(at * 1000).toLocaleString();
const statusLabel = (status: string) => status.replaceAll("_", " ");

function CategoryFields({ defaults, severity }: { defaults?: string[]; severity: number }) {
  return <div className="bi-filters">
    <label>Notification categories<select name="categories" multiple defaultValue={defaults ?? []}>
      {Object.entries(categories).filter(([key]) => key !== "sample")
        .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>
    <label>Minimum severity<select name="severity" defaultValue={severity}>
      <option value={1}>Any severity</option><option value={2}>Medium and high</option><option value={3}>High only</option>
    </select></label>
  </div>;
}

function RecipientRouting({ snapshot, run }: { snapshot: Snapshot; run: Run }) {
  const [user, setUser] = useState("");
  const recipient = snapshot.recipients.find(row => row.user_id === user);
  return <article><h2>Recipient routing and verification</h2>
    <label>Account<select value={user} onChange={event => setUser(event.target.value)}>
      <option value="">Choose an account</option>{snapshot.accounts.map(account => <option value={account.id} key={account.id}>{account.username}</option>)}
    </select></label>
    {user && !recipient && <p>This account must save a number and preferences first.</p>}
    {recipient && <div key={recipient.user_id + recipient.revision}>
      <p>Number ending {recipient.suffix} · {recipient.consent_at ? "Opted in" : "Opted out"} · {recipient.verified_at ? "Verified" : "Verification required"}</p>
      <Form submit="Save routing" onSave={data => run("/recipients/" + user, "PUT", {
        enabled: data.has("enabled"), stores: data.getAll("stores"), categories: data.getAll("categories"),
        min_severity: Number(value(data, "severity")),
      })}>
        <label>Authorized Stores<select name="stores" multiple defaultValue={recipient.stores}>
          {snapshot.stores.map(store => <option key={store.id} value={store.id}>{store.name}</option>)}
        </select></label>
        <CategoryFields defaults={recipient.categories} severity={recipient.min_severity} />
        <label className="check"><input type="checkbox" name="enabled" defaultChecked={Boolean(recipient.enabled)} />Enable routing</label>
      </Form>
      <Form submit="Record independent verification" onSave={data => run("/recipients/" + user + "/verify", "POST", {
        verified_phone: value(data, "verifiedPhone"), method: value(data, "method"), recipient_revision: recipient.revision,
      })}>
        <p>Confirm the account holder controls the exact number in person or through an independently obtained callback number.</p>
        <div className="bi-filters">
          <label>Independently verified phone<input type="password" name="verifiedPhone" maxLength={40} autoComplete="off" required /></label>
          <label>Verification method<select name="method"><option value="in_person">In person</option>
            <option value="independent_callback">Independent callback</option></select></label>
        </div>
        <label className="check"><input type="checkbox" required />I independently verified the exact number and account holder.</label>
      </Form>
    </div>}
  </article>;
}

export function Notifications({ owner }: { owner: boolean }) {
  const [revision, setRevision] = useState(0);
  const [store, setStore] = useState("");
  const [selected, setSelected] = useState("");
  const [notice, setNotice] = useState("");
  const snapshot = useData<Snapshot>(path + (store ? "?store=" + store : ""), revision);
  const history = useData<History>(selected ? path + "/" + selected : null, revision);
  const run: Run = async (route, method, data) => {
    setNotice("");
    const result = await api<{ status: string }>(path + route, method, data);
    setNotice(route === "/simulate" ? "Simulation recorded. No external delivery." : "Notification settings updated.");
    if (route.endsWith("/reconcile")) setNotice("Provider status checked · " + statusLabel(result.status));
    setRevision(current => current + 1);
  };
  return <div className="operations-workspace">
    <header className="workspace-banner"><div><h1>WhatsApp notifications</h1><p>Retail alerts, consent and delivery history</p></div>
      <button className="button-secondary" onClick={() => setRevision(v => v + 1)}>Reload notifications</button></header>
    {notice && <p role="status">{notice}</p>}
    <DataState load={snapshot}>{data => <>
      <article><h2>Delivery history</h2>
        <p>{data.policy.provider === "simulate" ? "Simulation" : "Twilio WhatsApp"} · {data.policy.stopped
          ? "Emergency stop active" : data.policy.enabled ? "Automatic delivery enabled" : "Automatic delivery disabled"}</p>
        <label>Store<select value={store} onChange={event => { setStore(event.target.value); setSelected(""); }}>
          <option value="">All authorized Stores</option>{data.stores.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <Table columns={["Notification", "Store", "Account", "Status", "Attempts", "Recorded"]} empty="No notifications in this scope."
          records={data.history.map(item => ({ id: item.id, cells: [
            <button className="button-secondary" onClick={() => setSelected(item.id)}>{categories[item.category]}</button>,
            item.store, item.username, statusLabel(item.status), item.attempts, time(item.created_at),
          ] }))} />
        {selected && (() => {
          const item = data.history.find(row => row.id === selected);
          return item && <><h3>{categories[item.category]} history</h3>
            <p>{item.reason}{item.status === "queued" && " · Eligible after " + time(item.next_retry)}</p>
            {owner && item.provider_sid && ["provider_accepted", "delivery_unknown"].includes(item.status) &&
              <Form submit="Check provider status" onSave={() => run("/" + selected + "/reconcile", "POST")} />}
            <DataState load={history}>{steps => <Table columns={["Time", "State", "Detail"]} empty="No history."
              records={steps.map((step, index) => ({ id: String(index), cells: [time(step.at), statusLabel(step.status), step.reason ?? "—"] }))} />}</DataState>
          </>;
        })()}
      </article>
      <article><h2>My recipient preferences</h2>
        <p>{data.recipient ? "Number ending " + data.recipient.suffix + (data.recipient.verified_at ? " · Verified" : " · Verification required")
          : "No recipient number saved."}</p>
        <Form submit="Save my consent and preferences" onSave={form => run("/preferences", "PUT", {
          phone: value(form, "phone").trim() || null, consent: form.has("consent"),
          categories: form.getAll("categories"), min_severity: Number(value(form, "severity")),
        })}>
          <label>International phone number<input type="tel" name="phone" maxLength={40} autoComplete="off"
            placeholder={data.recipient ? "Enter only to change number" : "+ country code and number"} required={!data.recipient} /></label>
          <CategoryFields defaults={data.recipient?.preferences} severity={data.recipient?.preferred_severity ?? 2} />
          <label className="check"><input type="checkbox" name="consent" defaultChecked={Boolean(data.recipient?.consent_at)} />
            I opt in to RetailOS WhatsApp alerts for my selected categories. Clear this box and save to opt out.</label>
        </Form>
      </article>
      {owner && <>
        <RecipientRouting snapshot={data} run={run} />
        <article><h2>Provider policy</h2>
          <p>{data.ready_for_live ? "Protected live configuration available." : "Live provider configuration unavailable."}</p>
          <Form submit="Save notification policy" onSave={form => run("/policy", "PUT", {
            enabled: form.has("enabled"), provider: value(form, "provider"), stopped: form.has("stopped"),
            cooldown: Number(value(form, "cooldown")), daily_limit: Number(value(form, "limit")),
            authorize_live: form.has("authorizeLive"),
          })}>
            <div className="bi-filters">
              <label>Provider<select name="provider" defaultValue={data.policy.provider}><option value="simulate">Simulation</option>
                <option value="twilio">Twilio WhatsApp</option></select></label>
              <label>Cooldown (minutes)<input type="number" name="cooldown" min={1} max={1440} defaultValue={data.policy.cooldown} required /></label>
              <label>Daily limit per recipient<input type="number" name="limit" min={1} max={25} defaultValue={data.policy.daily_limit} required /></label>
            </div>
            <label className="check"><input type="checkbox" name="enabled" defaultChecked={Boolean(data.policy.enabled)} />Enable automatic alerts</label>
            <label className="check"><input type="checkbox" name="stopped" defaultChecked={Boolean(data.policy.stopped)} />Emergency stop active</label>
            <label className="check"><input type="checkbox" name="authorizeLive" />I expressly authorize real WhatsApp delivery if Twilio is enabled.</label>
          </Form>
          <Form submit="Emergency disable notifications" onSave={() => run("/stop", "POST")} />
          <Form submit="Run notification simulation" onSave={form => run("/simulate", "POST", { store_id: value(form, "sampleStore") })}>
            <label>Simulation Store<select name="sampleStore" required defaultValue=""><option value="">Choose a Store</option>
              {data.stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          </Form>
        </article>
      </>}
    </>}</DataState>
  </div>;
}
