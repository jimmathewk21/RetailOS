import { useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { DataState, Table, useData, value } from "./retail-shared";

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
  assignment: { organization_name: string; organization_id: string; master_id: string;
    store_name: string; store_code: string; store_id: string; device_id: string } | null;
};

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

export function StoreNetwork() {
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
          <p className="bi-notice">Catalog and stock setup pending. Checkout is unavailable until bootstrap is supported.</p>
          <Form submit="Check Master connection" onSave={async () => {
            setConnected(false);
            setUpdated(await api(endpoint + "/check", "POST", undefined, 15000));
            setConnected(true);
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
