import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { DataState, money, Table, useData, value } from "./retail-shared";
import { paymentName } from "./pos-receipt";
import type { PaymentMethod } from "./retail-shared";
import type { Product } from "./retail-shared";

const endpoint = "/network";
const timestamp = (seconds: number) => new Date(seconds * 1000).toLocaleString();
const observed = (seconds: number | null) => seconds === null ? "No report" : timestamp(seconds);
const count = (amount: number) => amount.toLocaleString("en-IN");
const contactLabels = { online: "Online", recent: "Recently seen", stale: "Stale", unknown: "Unknown", revoked: "Revoked", inactive: "Inactive" };
type Contact = keyof typeof contactLabels;
type Enrollment = { id: string; store: string; expires_at: number; redeemed_at: number | null; cancelled_at: number | null };
type Device = { id: string; store: string; store_id: string; store_active: boolean; last_contact: number; revoked_at: number | null };
type NetworkStore = {
  id: string; name: string; code: string; city: string; contact_state: Contact;
  device_id: string | null; last_contact: number | null; last_sync: number | null; pending: number | null;
  blocked_reason: string | null; blocked_event: string | null; published_revision: number; applied_revision: number;
  posted_orders: number; reversals: number; revenue_minor: number; balances: number; units: number; at_or_below_threshold: number;
};
type WarehouseStatus = { published_at: string | null; pending: boolean; last_failure: string | null };
type MasterStatus = {
  organization_id: string; organization_name: string; master_id: string;
  listener: { address: string; port: number } | null; enrollments: Enrollment[]; devices: Device[];
  checked_at: number; counts: { stores: number; enrolled: number; revoked: number; blocked: number };
  stores: NetworkStore[]; warehouse: WarehouseStatus;
};
type StoreStatus = {
  address?: string; trust_sha256?: string; bootstrap: string;
  sync: { catalog_revision: number; last_contact: number | null; last_success: number | null;
    pending: number; acknowledged: number; error: string | null; contact_state: Contact };
  assignment: { organization_name: string; organization_id: string; master_id: string;
    store_name: string; store_code: string; store_id: string; device_id: string } | null;
};
type CatalogSnapshot = { catalog: { revision: number; products: (Product & { threshold: number })[] } | null };
type StoreSummary = {
  inventory: { product_id: string; sku: string; name: string; quantity: number; threshold: number }[];
  payments: { method: PaymentMethod; posted_count: number; posted_minor: number; net_minor: number }[];
};

function Metrics({ items }: { items: [string, ReactNode][] }) {
  return <dl className="bi-cards network-metrics">{items.map(([label, amount]) =>
    <div key={label}><dt>{label}</dt><dd>{amount}</dd></div>)}</dl>;
}

function ContactBadge({ state }: { state: Contact }) {
  const color = state === "online" ? "in" : state === "revoked" || state === "stale" ? "out" : "low";
  return <span className={`stock-badge stock-${color}`}>{contactLabels[state]}</span>;
}

function Publication({ warehouse }: { warehouse: WarehouseStatus }) {
  const message = warehouse.last_failure ? "Publication failed" : !warehouse.published_at ? "Awaiting first publication"
    : warehouse.pending ? "Updates pending" : "Warehouse up to date";
  return <div className="dashboard-freshness" role="status">
    <span className={warehouse.pending || warehouse.last_failure ? "status-dot is-pending" : "status-dot"} />
    <strong>{message}</strong>
    {warehouse.published_at && <span>Last published {new Date(warehouse.published_at).toLocaleString()}</span>}
    {warehouse.last_failure && <span>Last failure {new Date(warehouse.last_failure).toLocaleString()}</span>}
  </div>;
}

function StoreDrilldown({ store, openReport, close }: { store: NetworkStore; openReport: () => void; close: () => void }) {
  const detail = useData<StoreSummary>(endpoint + "/stores/" + store.id + "/summary", 0, 5000);
  return <article aria-labelledby="network-store-heading">
    <div className="workspace-heading"><div><h2 id="network-store-heading">{store.name}</h2>
      <p>{[store.code, store.city].filter(Boolean).join(" · ")}</p></div>
      <div className="actions"><button onClick={openReport}>Open Store analytics</button>
        <button className="button-secondary" onClick={close}>Close Store details</button></div></div>
    <Metrics items={[["Net sales accepted", money(store.revenue_minor)], ["Posted orders", count(store.posted_orders)],
      ["Reversed orders", count(store.reversals)], ["Units recorded on hand", count(store.units)]]} />
    <dl className="network-facts">
      <div><dt>Connectivity</dt><dd><ContactBadge state={store.contact_state} /></dd></div>
      <div><dt>Last authenticated contact</dt><dd>{observed(store.last_contact)}</dd></div>
      <div><dt>Last successful synchronization</dt><dd>{observed(store.last_sync)}</dd></div>
      <div><dt>Pending events reported</dt><dd>{store.pending === null ? "Unknown" : count(store.pending)}</dd></div>
      <div><dt>Catalog</dt><dd>{store.applied_revision || "Awaiting install"} / {store.published_revision || "Unpublished"}</dd></div>
      <div><dt>Balances at or below threshold</dt><dd>{count(store.at_or_below_threshold)} of {count(store.balances)}</dd></div>
    </dl>
    {store.blocked_reason && <p className="bi-notice wrap-id">Delivery blocked ({store.blocked_reason}). Event {store.blocked_event}.</p>}
    <DataState load={detail}>{current => <>
      <h3>Accepted payments</h3>
      <Table columns={["Method", "Posted payments", "Posted amount", "Net after reversals"]} empty="No payments received."
        records={current.payments.map(row => ({ id: row.method,
          cells: [paymentName[row.method], count(row.posted_count), money(row.posted_minor), money(row.net_minor)] }))} />
      <h3>Accepted stock balances</h3>
      <Table columns={["SKU", "Product", "On hand", "Threshold"]} empty="No stock balances received."
        records={current.inventory.map(row => ({ id: row.product_id, cells: [row.sku, row.name, count(row.quantity), count(row.threshold)] }))} />
    </>}</DataState>
  </article>;
}

function CatalogSetup({ stores }: { stores: Store[] }) {
  const [store, setStore] = useState("");
  const path = store ? endpoint + "/stores/" + store + "/catalog" : null;
  const snapshot = useData<CatalogSnapshot>(path);
  return <article><h2>Store catalog</h2>
    <label>Catalog store<select name="catalogStore" value={store} onChange={event => setStore(event.target.value)}>
      <option value="">Choose a store</option>
      {stores.filter(item => item.active).map(item => <option value={item.id} key={item.id}>{item.name} ({item.code})</option>)}
    </select></label>
    {path && <DataState load={snapshot}>{({ catalog }) => <CatalogDraft key={store} path={path} catalog={catalog} />}</DataState>}
  </article>;
}

function CatalogDraft({ path, catalog }: { path: string; catalog: CatalogSnapshot["catalog"] }) {
  const [search, setSearch] = useState("");
  const [revision, setRevision] = useState(catalog?.revision ?? 0);
  const [locked, setLocked] = useState(catalog?.products.map(product => product.id) ?? []);
  const [draft, setDraft] = useState<{ product: Product; opening: number; threshold: number }[]>(() => (catalog?.products ?? []).map(product => ({
    product, opening: 0, threshold: product.threshold,
  })));
  const products = useData<Product[]>("/products?q=" + encodeURIComponent(search));
  function change(id: string, field: "opening" | "threshold", amount: number) {
    setDraft(current => current.map(row => row.product.id === id ? { ...row, [field]: amount } : row));
  }
  return <>
    <p>{revision ? "Published revision " + revision : "No catalog published. Set opening stock for the first revision."}</p>
    <label>Find Master products<input type="search" maxLength={100} placeholder="SKU or product name"
      value={search} onChange={event => setSearch(event.target.value)} /></label>
    <DataState load={products}>{items => {
      const choices = items.filter(product => !draft.some(row => row.product.id === product.id));
      return choices.length ? <Form submit="Add product to draft" onSave={async form => {
        const product = choices.find(item => item.id === value(form, "catalogProduct"));
        if (product) setDraft(current => [...current, { product, opening: 0, threshold: 0 }]);
      }}><label>Master product<select name="catalogProduct" required defaultValue="">
        <option value="">Choose a product</option>
        {choices.map(product => <option key={product.id} value={product.id}>{product.name} ({product.sku})</option>)}
      </select></label></Form> : <p>No unassigned products match this search.</p>;
    }}</DataState>
    {draft.length > 0 && <Form submit="Publish Store catalog" onSave={async () => {
      const result = await api<{ revision: number }>(path, "PUT", {
        items: draft.map(({ product, opening, threshold }) => ({ product_id: product.id, opening, threshold })),
      });
      setRevision(result.revision);
      setLocked(draft.map(row => row.product.id));
      setDraft(current => current.map(row => ({ ...row, opening: 0 })));
    }}>
      <Table columns={["Product", ...(!revision ? ["Opening units"] : []), "Low-stock threshold", "Assignment"]}
        empty="Add a product to the draft." records={draft.map(({ product, opening, threshold }) => ({
          id: product.id, cells: [product.name + " (" + product.sku + ")",
            ...(!revision ? [<input aria-label={product.sku + " opening units"} type="number" min={0} max={1000000}
              required value={opening} onChange={event => change(product.id, "opening", Number(event.target.value))} />] : []),
            <input aria-label={product.sku + " low-stock threshold"} type="number" min={0} max={1000000000}
              required value={threshold} onChange={event => change(product.id, "threshold", Number(event.target.value))} />,
            locked.includes(product.id) ? "Published" : <button type="button" className="button-secondary"
              onClick={() => setDraft(current => current.filter(row => row.product.id !== product.id))}>Remove draft row</button>,
          ],
        }))} />
    </Form>}
  </>;
}

export function MasterNetwork({ manageStores, openReport }: { manageStores: () => void; openReport: (store: string) => void }) {
  const [revision, setRevision] = useState(0);
  const [issued, setIssued] = useState<{ id: string; code: string; expires_at: number }>();
  const [action, setAction] = useState<{ path: string; name: string; id: string }>();
  const [selected, setSelected] = useState("");
  const status = useData<MasterStatus>(endpoint, revision, 5000);
  const stores = useData<Store[]>("/stores");
  function refresh() { setRevision(r => r + 1); }
  return <div className="operations-workspace">
    <header className="workspace-banner"><div><h1>Master network</h1><p>{status.data?.organization_name ?? "Store operations and device access"}</p></div>
      <button className="button-secondary" onClick={manageStores}>Manage store registry</button></header>
    <DataState load={status}>{current => <>
      <Metrics items={[["Registered Stores", count(current.counts.stores)], ["Enrolled devices", count(current.counts.enrolled)],
        ["Revoked devices", count(current.counts.revoked)], ["Stores with blocked delivery", count(current.counts.blocked)]]} />
      <Publication warehouse={current.warehouse} />
      <article>
        <div className="workspace-heading"><div><h2>Store operations</h2>
          <p>Master accepted totals · Checked {timestamp(current.checked_at)}</p></div>
          <button className="button-secondary" onClick={refresh}>Reload network status</button></div>
        <Table columns={["Store", "Contact", "Pending reported", "Catalog applied / issued", "Net sales accepted", "Units on hand"]}
          empty="Register a Store to start tracking operations."
          records={current.stores.map(store => ({ id: store.id, cells: [
            <button className="button-secondary" aria-label={`View ${store.name}`} onClick={() => setSelected(store.id)}>{store.name}</button>,
            <div className="network-contact"><ContactBadge state={store.contact_state} /><small>{observed(store.last_contact)}</small></div>,
            store.blocked_reason ? <span className="stock-badge stock-out">Blocked · {store.pending ?? "unknown"}</span> : store.pending ?? "Unknown",
            `${store.applied_revision || "—"} / ${store.published_revision || "—"}`,
            store.applied_revision ? money(store.revenue_minor) : "Awaiting setup",
            store.applied_revision ? count(store.units) : "Awaiting setup",
          ] }))} />
      </article>
      {current.stores.filter(store => store.id === selected).map(store => <StoreDrilldown key={store.id} store={store}
        openReport={() => openReport(store.id)} close={() => setSelected("")} />)}
      <article><h2>{current.organization_name}</h2>
        <p className="wrap-id">Organization {current.organization_id}</p><p className="wrap-id">Master {current.master_id}</p>
        <p>{current.listener ? `TLS listener · ${current.listener.address}:${current.listener.port}` : "Network listener disabled. Configure TLS to enable enrollment."}</p>
        {current.listener && <DataState load={stores}>{list => {
          const eligible = list.filter(item => item.active && !current.devices.some(device => device.store_id === item.id));
          return eligible.length ? <Form submit="Create enrollment code" onSave={async form => {
            const id = value(form, "enrollmentStore");
            setIssued(await api(endpoint + "/stores/" + id + "/enrollments", "POST"));
            refresh();
          }}><label>Eligible store<select name="enrollmentStore" required defaultValue="">
            <option value="">Choose a store</option>{eligible.map(store => <option value={store.id} key={store.id}>{store.name} ({store.code})</option>)}
          </select></label></Form> : <p>No active stores are eligible for a new device.</p>;
        }}</DataState>}
        {issued && <div className="bi-notice"><strong>Share this code over a trusted channel</strong>
          <p className="wrap-id"><code className="enrollment-code">{issued.code}</code></p>
          <p>Expires {timestamp(issued.expires_at)}. The code is displayed only here.</p>
          <button className="button-secondary" onClick={() => setIssued(undefined)}>Hide enrollment code</button>
        </div>}
      </article>
      <article><h2>Enrolled devices</h2>
        <Table columns={["Store", "Device", "Status", "Last authenticated contact", "Access"]} empty="No devices enrolled."
          records={current.devices.map(device => ({ id: device.id, cells: [
            device.store, <span className="wrap-id">{device.id}</span>, device.revoked_at ? "Revoked" : device.store_active ? "Enrolled" : "Store inactive",
            timestamp(device.last_contact), device.revoked_at ? "Revoked" : <button className="button-secondary" onClick={() => setAction({
              path: "/devices/", name: "Revoke device", id: device.id,
            })}>Revoke device</button>,
          ] }))} />
        <h3>Enrollment activity</h3>
        <Table columns={["Store", "Expires", "Status", "Access"]} empty="No enrollment codes issued."
          records={current.enrollments.map(entry => {
            const state = entry.redeemed_at ? "Redeemed" : entry.cancelled_at ? "Cancelled" : entry.expires_at * 1000 <= Date.now() ? "Expired" : "Unused";
            return { id: entry.id, cells: [entry.store, timestamp(entry.expires_at), state, state === "Unused"
              ? <button className="button-secondary" onClick={() => setAction({ path: "/enrollments/", name: "Cancel enrollment", id: entry.id })}>Cancel enrollment</button>
              : state] };
          })} />
        {action && <div className="bi-notice">
          <Form submit={"Confirm " + action.name.toLowerCase()} onSave={async () => {
            await api(endpoint + action.path + action.id, "DELETE");
            if (issued?.id === action.id) setIssued(undefined);
            setAction(undefined);
            refresh();
          }}><p>{action.path === "/devices/" ? "Master will reject the next authenticated request. The Store can continue offline." : "The code will no longer be usable."}</p></Form>
          <button className="button-secondary" onClick={() => setAction(undefined)}>Keep access</button>
        </div>}
      </article>
    </>}</DataState>
    <DataState load={stores}>{list => <CatalogSetup stores={list} />}</DataState>
  </div>;
}

export function StoreNetwork({ owner, canSync, refreshIdentity }: {
  owner: boolean; canSync: boolean; refreshIdentity: () => Promise<void>;
}) {
  const [revision, setRevision] = useState(0);
  const [message, setMessage] = useState("");
  const status = useData<StoreStatus>(endpoint, revision, 4000);
  const ready = status.data?.bootstrap === "ready";

  useEffect(() => {
    if (ready) void refreshIdentity();
  }, [ready, refreshIdentity]);

  async function run(action: string, data?: object) {
    setMessage("");
    const result = await api<StoreStatus>(endpoint + action, "POST", data, 15000);
    if (action === "/check" || action === "/enroll") setMessage("Authenticated connection verified");
    else setMessage(result.sync.error ?? (result.sync.pending ? "Events remain queued for delivery." : "No pending events."));
    setRevision(current => current + 1);
  }

  return <div className="operations-workspace">
    <header className="workspace-banner"><div><h1>Store network</h1>
      <p>{status.data?.assignment?.store_name ?? "Store enrollment and synchronization"}</p></div></header>
    <DataState load={status}>{current => <article>
        {current.assignment ? <>
          <div className="workspace-heading"><div><h2>{current.assignment.store_name}</h2>
            <p>{current.assignment.organization_name} · {current.assignment.store_code}</p></div>
            <ContactBadge state={current.sync.contact_state} /></div>
          <p className={ready ? undefined : "bi-notice"}>{ready
            ? "Catalog and stock ready. Checkout and inventory work offline."
            : "Catalog and stock setup pending. Your Master must publish a catalog before checkout."}</p>
          <p>Store model training is available from the Master workspace.</p>
          <Metrics items={[["Catalog revision", current.sync.catalog_revision || "Awaiting catalog"],
            ["Pending events", count(current.sync.pending)], ["Acknowledged events", count(current.sync.acknowledged)]]} />
          <dl className="network-facts">
            <div><dt>Last authenticated Master contact</dt><dd>{observed(current.sync.last_contact)}</dd></div>
            <div><dt>Last successful synchronization</dt><dd>{observed(current.sync.last_success)}</dd></div>
          </dl>
          {current.sync.error && <p role="status" className="bi-notice">{current.sync.error}</p>}
          <div className="actions">
            {canSync && <Form submit="Sync now" onSave={() => run("/sync")} />}
            {owner && <Form submit="Check Master connection" onSave={() => run("/check")} />}
          </div>
          {owner && <details><summary>Connection settings</summary>
            <TrustDetails status={current} />
            <dl className="network-facts">
              <div><dt>Device</dt><dd className="wrap-id">{current.assignment.device_id}</dd></div>
              <div><dt>Store identity</dt><dd className="wrap-id">{current.assignment.store_id}</dd></div>
            </dl>
          </details>}
        </> : owner ? <>
          <h2>Connect to Master</h2>
          <TrustDetails status={current} />
          <Form submit="Enroll Store device" onSave={data => run("/enroll", { code: value(data, "deviceEnrollmentCode").trim() })}>
            <label>Enrollment code<input name="deviceEnrollmentCode" type="password" autoComplete="off" minLength={43} maxLength={43} required /></label>
            <label className="check"><input type="checkbox" required /> I verified the Master address and CA fingerprint with the owner.</label>
          </Form>
        </> : <p>The local owner must enroll this Store before operations can begin.</p>}
        {message && <p role="status">{message}</p>}
    </article>}</DataState>
  </div>;
}

function TrustDetails({ status }: { status: StoreStatus }) {
  return <dl className="network-facts">
    <div><dt>Master address</dt><dd className="wrap-id">{status.address}</dd></div>
    <div><dt>Configured Master CA fingerprint</dt><dd className="wrap-id">{status.trust_sha256}</dd></div>
  </dl>;
}
