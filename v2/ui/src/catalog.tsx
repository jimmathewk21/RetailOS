import { useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { DataState, minor, money, Pager, stamp, Table, useData, value } from "./retail-shared";
import type { Customer, Product } from "./retail-shared";

export function Catalog({ kind, owner }: { kind: "Products" | "Customers" | "Stores"; owner: boolean }) {
  const route = "/" + kind.toLowerCase();
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [edit, setEdit] = useState<Product | Customer | Store | null>();
  const [notice, setNotice] = useState("");
  const qs = new URLSearchParams({ q: search, offset: String(offset) });
  if (status) qs.set("active", status);
  if (category) qs.set("category", category);
  const load = useData<(Product | Customer | Store)[]>(route + (kind === "Stores" ? "" : "?" + qs), revision);

  async function save(data: FormData) {
    const common = { name: value(data, "name"), active: data.has("active") };
    let body: object = common;
    if (kind === "Products") body = { ...common, sku: value(data, "sku"), category: value(data, "category"),
      price_minor: minor(value(data, "price")), cost_minor: minor(value(data, "cost")) };
    if (kind === "Stores") body = { ...common, code: value(data, "code"), city: value(data, "city"), region: value(data, "region") };
    if (kind === "Customers") body = { ...common, contact: value(data, "contact") };
    await api(edit ? route + "/" + edit.id : route, edit ? "PUT" : "POST", body);
    setEdit(undefined);
    setRevision(revision + 1);
    setNotice(edit ? "Changes saved." : "Record created.");
  }

  return <><h1>{kind}</h1><article>
    <div className="filters">
      <label>Search<input value={search} maxLength={100} onChange={e => { setSearch(e.target.value); setOffset(0); }} /></label>
      {kind === "Products" && <label>Category<input value={category} maxLength={100} onChange={e => { setCategory(e.target.value); setOffset(0); }} /></label>}
      <label>Status<select value={status} onChange={e => { setStatus(e.target.value); setOffset(0); }}>
        <option value="">All statuses</option><option value="true">Active</option><option value="false">Inactive</option>
      </select></label>
    </div>
    {owner && <button onClick={() => { setEdit(null); setNotice(""); }}>New {kind === "Customers" ? "customer" : kind === "Products" ? "product" : "store"}</button>}
    {notice && <p role="status">{notice}</p>}
    <DataState load={load}>{items => {
      const visible = kind === "Stores" ? (items as Store[]).filter(store =>
        [store.code, store.name, store.city, store.region].some(text => text.toLowerCase().includes(search.toLowerCase()))
        && (!status || Boolean(store.active) === (status === "true"))) : items;
      const cols = kind === "Products" ? ["SKU", "Name", "Category", ...(owner ? ["Cost"] : []), "Selling price"]
        : kind === "Stores" ? ["Store code", "Name", "City", "Region"]
        : owner ? ["Name", "Contact", "Registered", "Customer ID"] : ["Name", "Customer ID"];
      return <><Table columns={[...cols, "Status", ...(owner ? ["Edit"] : [])]} empty="No matching records." records={visible.map(item => {
        const fields = "sku" in item ? [item.sku, item.name, item.category,
          ...(owner && item.cost_minor !== undefined ? [money(item.cost_minor)] : []), money(item.price_minor)]
          : "code" in item ? [item.code, item.name, item.city, item.region]
          : owner ? [item.name, item.contact || "—", item.registered_at ? stamp(item.registered_at) : "—", item.id]
          : [item.name, item.id];
        return { id: item.id, cells: [...fields, item.active ? "Active" : "Inactive",
          ...(owner ? [<button aria-label={"Edit " + item.name} onClick={() => { setEdit(item); setNotice(""); }}>Edit</button>] : [])] };
      })} />
      {kind !== "Stores" && <Pager offset={offset} count={items.length} change={setOffset} />}</>;
    }}</DataState>
  </article>
  {owner && edit !== undefined && <article className="editor"><h2>{edit ? "Edit record" : "New record"}</h2>
    <Form key={edit?.id ?? "new"} onSave={save} submit="Save record">
      <label>Name<input name="name" required maxLength={100} defaultValue={edit?.name} /></label>
      {kind === "Products" && <>
        <label>SKU<input name="sku" required maxLength={48} defaultValue={(edit as Product | null)?.sku} /></label>
        <label>Category<input name="category" required maxLength={100} defaultValue={(edit as Product | null)?.category} /></label>
        <label>Cost (₹)<input name="cost" required inputMode="decimal" defaultValue={edit ? (((edit as Product).cost_minor ?? 0) / 100).toFixed(2) : ""} /></label>
        <label>Selling price (₹)<input name="price" required inputMode="decimal" defaultValue={edit ? ((edit as Product).price_minor / 100).toFixed(2) : ""} /></label>
      </>}
      {kind === "Stores" && <>
        <label>Store code<input name="code" required maxLength={32} defaultValue={(edit as Store | null)?.code} /></label>
        <label>City<input name="city" maxLength={100} defaultValue={(edit as Store | null)?.city} /></label>
        <label>Region<input name="region" maxLength={100} defaultValue={(edit as Store | null)?.region} /></label>
      </>}
      {kind === "Customers" && <label>Contact (optional)<input name="contact" maxLength={150} defaultValue={(edit as Customer | null)?.contact} /></label>}
      <label className="check"><input type="checkbox" name="active" defaultChecked={edit ? Boolean(edit.active) : true} /> Active</label>
    </Form>
    <button onClick={() => setEdit(undefined)}>Close editor</button>
  </article>}</>;
}
