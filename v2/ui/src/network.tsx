import { useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { DataState, Table, useData, value } from "./retail-shared";
import type { Product } from "./retail-shared";

const endpoint = "/network";
const timestamp = (seconds: number) => new Date(seconds * 1000).toLocaleString();
type Enrollment = { id: string; store: string; expires_at: number; redeemed_at: number | null; cancelled_at: number | null };
type Device = { id: string; store: string; store_id: string; store_active: boolean; last_contact: number; revoked_at: number | null };
type MasterStatus = {
  organization_id: string; organization_name: string; master_id: string;
  listener: { address: string; port: number } | null; enrollments: Enrollment[]; devices: Device[];
};
type StoreStatus = {
  address: string; trust_sha256: string; protocol_version: number; bootstrap: string;
  sync: { catalog_revision: number; last_contact: number | null; last_success: number | null;
    pending: number; acknowledged: number; error: string | null };
  assignment: { organization_name: string; organization_id: string; master_id: string;
    store_name: string; store_code: string; store_id: string; device_id: string } | null;
};
type CatalogSnapshot = { catalog: { revision: number; products: (Product & { threshold: number })[] } | null };

function CatalogSetup({ stores }: { stores: Store[] }) {
  const [store, setStore] = useState("");
  const path = store ? endpoint + "/stores/" + store + "/catalog" : null;
  const snapshot = useData<CatalogSnapshot>(path);
  return <article><h2>Store catalog</h2>
    <label>Catalog store<select value={store} onChange={event => setStore(event.target.value)}>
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

export function MasterNetwork({ manageStores }: { manageStores: () => void }) {
  const [revision, setRevision] = useState(0);
  const [issued, setIssued] = useState<{ id: string; code: string; expires_at: number }>();
  const [action, setAction] = useState<{ path: string; name: string; id: string }>();
  const status = useData<MasterStatus>(endpoint, revision);
  const stores = useData<Store[]>("/stores", revision);
  function refresh() { setRevision(r => r + 1); }
  return <div className="operations-workspace">
    <header className="workspace-banner"><div><h1>Master network</h1><p>Register stores, issue enrollment codes and manage device access.</p></div>
      <button className="button-secondary" onClick={manageStores}>Manage store registry</button></header>
    <DataState load={status}>{current => <>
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
      <DataState load={stores}>{list => <CatalogSetup stores={list} />}</DataState>
      <article><div className="workspace-heading"><h2>Enrolled devices</h2><button className="button-secondary" onClick={refresh}>Reload network status</button></div>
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
          }}><p>{action.path === "/devices/" ? "The device will fail its next authenticated request. Replacement is deferred." : "The code will no longer be usable."}</p></Form>
          <button className="button-secondary" onClick={() => setAction(undefined)}>Keep access</button>
        </div>}
      </article>
    </>}</DataState>
  </div>;
}

export function StoreNetwork({ refreshIdentity }: { refreshIdentity: () => Promise<void> }) {
  const status = useData<StoreStatus>(endpoint);
  const [updated, setUpdated] = useState<StoreStatus>();
  const [connected, setConnected] = useState(false);
  const current = updated ?? status.data;
  return <div className="operations-workspace">
    <header className="workspace-banner"><div><h1>Store network</h1><p>Enroll this Store with its trusted Master and verify the assigned identity.</p></div></header>
    <article><h2>Master connection</h2>
      <DataState load={status}>{() => current && <>
        <dl>
          <div><dt>Master address</dt><dd className="wrap-id">{current.address}</dd></div>
          <div><dt>Configured Master CA fingerprint</dt><dd className="wrap-id">{current.trust_sha256}</dd></div>
          <div><dt>Connection</dt><dd>{connected ? "Authenticated connection verified" : "Connection not verified in this view"}</dd></div>
        </dl>
        {current.assignment ? <>
          <h3>Assigned Store</h3>
          <p>{current.assignment.organization_name} · {current.assignment.store_name} ({current.assignment.store_code})</p>
          <dl>
            <div><dt>Device</dt><dd className="wrap-id">{current.assignment.device_id}</dd></div>
            <div><dt>Store identity</dt><dd className="wrap-id">{current.assignment.store_id}</dd></div>
            <div><dt>Master identity</dt><dd className="wrap-id">{current.assignment.master_id}</dd></div>
          </dl>
          <p className="bi-notice">{current.bootstrap === "ready"
            ? "Catalog and stock ready. Checkout and inventory work offline."
            : "Catalog and stock setup pending. Your Master must publish a catalog before checkout."}</p>
          <dl className="bi-cards">
            <div><dt>Catalog revision</dt><dd>{current.sync.catalog_revision || "Awaiting catalog"}</dd></div>
            <div><dt>Pending events</dt><dd>{current.sync.pending}</dd></div>
            <div><dt>Acknowledged events</dt><dd>{current.sync.acknowledged}</dd></div>
          </dl>
          {current.sync.error && <p role="status" className="bi-notice">{current.sync.error}</p>}
          <Form submit="Sync now" onSave={async () => {
            setUpdated(await api(endpoint + "/sync", "POST", undefined, 15000));
            await refreshIdentity();
          }} />
          <Form submit="Check Master connection" onSave={async () => {
            setConnected(false);
            setUpdated(await api(endpoint + "/check", "POST", undefined, 15000));
            setConnected(true);
            await refreshIdentity();
          }} />
        </> : <Form submit="Enroll Store device" onSave={async data => {
          setConnected(false);
          setUpdated(await api(endpoint + "/enroll", "POST", { code: value(data, "deviceEnrollmentCode").trim() }, 15000));
          setConnected(true);
        }}>
          <label>Enrollment code<input name="deviceEnrollmentCode" type="password" autoComplete="off" minLength={43} maxLength={43} required /></label>
          <label className="check"><input type="checkbox" required /> I verified the Master address and CA fingerprint with the owner.</label>
        </Form>}
      </>}</DataState>
    </article>
  </div>;
}
