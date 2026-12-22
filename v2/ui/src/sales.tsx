import { useRef, useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { DataState, money, Pager, stamp, Table, uid, useData, value } from "./retail-shared";
import type { Customer, Order, OrderDetail, Product } from "./retail-shared";
import { StorePicker } from "./stock";

export function Orders({ stores, canPost, canReverse }: { stores: Store[]; canPost: boolean; canReverse: boolean }) {
  const [id, setId] = useState(stores.find(store => store.active)?.id ?? stores[0]?.id ?? "");
  const store = stores.find(item => item.id === id);
  return <><h1>Orders</h1><StorePicker stores={stores} id={id} choose={setId} />
    {store ? <OrderWorkspace key={id} store={store} canPost={canPost && Boolean(store.active)} canReverse={canReverse} />
      : <p>Choose an assigned store to view orders.</p>}</>;
}

function OrderWorkspace({ store, canPost, canReverse }: { store: Store; canPost: boolean; canReverse: boolean }) {
  const path = `/stores/${store.id}/orders`;
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState("");
  const q = new URLSearchParams({ q: search, offset: String(offset), ...(status ? { reversed: status } : {}) });
  const orders = useData<Order[]>(path + "?" + q, revision);
  const selectedOrder = useData<OrderDetail>(selected ? path + "/" + selected : null, revision);
  return <>
    <div className="actions">{canPost && <button onClick={() => setCreating(!creating)}>{creating ? "Close order form" : "Create order"}</button>}</div>
    {creating && <OrderForm path={path} posted={id => {
      setSelected(id); setNotice("Order posted."); setCreating(false); setRevision(revision + 1); setOffset(0);
    }} />}
    {notice && <p role="status">{notice}</p>}
    {selected && <article><h2>Order details</h2>
      <DataState load={selectedOrder}>{order => <>
        <p className="wrap-id">{order.id}</p>
        <dl><div><dt>Status</dt><dd>{order.reversal_id ? "Reversed" : "Posted"}</dd></div>
          <div><dt>Customer</dt><dd>{order.customer_name ?? "Anonymous sale"}</dd></div>
          <div><dt>Posted</dt><dd>{stamp(order.posted_at)} · {order.username}</dd></div>
          <div><dt>Order total</dt><dd>{money(order.total_minor)}</dd></div>
          {order.reversed_at && <div><dt>Reversed</dt><dd>{stamp(order.reversed_at)} · {order.reversal_reason}</dd></div>}</dl>
        <Table columns={["SKU", "Product", "Quantity", "Unit price", "Line total"]} empty="No order items."
          records={order.items.map(line => ({ id: line.product_id, cells: [line.sku, line.name, line.quantity, money(line.price_minor), money(line.total_minor)] }))} />
        {canReverse && !order.reversal_id && <Form key={order.id} submit="Reverse posted order" onSave={async data => {
          await api(path + "/" + order.id + "/reverse", "POST", { reason: value(data, "reason") });
          setNotice("Order reversed and stock restored.");
          setRevision(revision + 1);
        }}><label>Reversal reason<input name="reason" required maxLength={100} /></label></Form>}
      </>}</DataState>
      <button onClick={() => setSelected("")}>Close details</button>
    </article>}
    <article><h2>Order history</h2>
      <div className="filters"><label>Find by order ID or customer<input value={search} maxLength={100} onChange={e => { setSearch(e.target.value); setOffset(0); }} /></label>
        <label>Status<select value={status} onChange={e => { setStatus(e.target.value); setOffset(0); }}>
          <option value="">All statuses</option><option value="false">Posted</option><option value="true">Reversed</option>
        </select></label></div>
      <DataState load={orders}>{items => <><Table columns={["Order", "Time", "Customer", "Total", "Status"]}
        empty="No orders match this filter." records={items.map(order => ({ id: order.id, cells: [
          <button aria-label={"View order " + order.id} onClick={() => { setSelected(order.id); setNotice(""); }}>{order.id.slice(0, 8)}</button>,
          stamp(order.posted_at), order.customer_name ?? "Anonymous sale", money(order.total_minor), order.reversal_id ? "Reversed" : "Posted",
        ] }))} /><Pager offset={offset} count={items.length} change={setOffset} /></>}</DataState>
    </article>
  </>;
}

function OrderForm({ path, posted }: { path: string; posted: (id: string) => void }) {
  const [productsQuery, setProductsQuery] = useState("");
  const [customerQuery, setCustomerQuery] = useState("");
  const [customer, setCustomer] = useState<Customer>();
  const [lines, setLines] = useState<{ key: string; product?: Product; quantity: string }[]>([{ key: uid(), quantity: "1" }]);
  const products = useData<Product[]>("/products?active=true&q=" + encodeURIComponent(productsQuery));
  const customers = useData<Customer[]>("/customers?active=true&q=" + encodeURIComponent(customerQuery));
  const choices = customers.data ?? [];
  const customerOptions = customer && !choices.some(item => item.id === customer.id) ? [customer, ...choices] : choices;
  const draft = useRef<{ signature: string; id: string } | null>(null);
  async function submit(data: FormData) {
    if (lines.some(line => !line.product)) throw new Error("Choose a product for each line.");
    const items = lines.map(line => ({ product_id: line.product!.id, quantity: Number(line.quantity) }));
    if (new Set(items.map(item => item.product_id)).size !== items.length) throw new Error("Use a single line per product.");
    const payload = { items, customer_id: value(data, "customer") || null };
    const signature = JSON.stringify(payload);
    if (draft.current?.signature !== signature) draft.current = { signature, id: uid() };
    const order = await api<OrderDetail>(path, "POST", { ...payload, request_id: draft.current.id });
    posted(order.id);
  }
  return <article><h2>Create order</h2>
    <Form submit="Post order" onSave={submit}>
      <div className="filters">
        <label>Find customer<input maxLength={100} value={customerQuery} onChange={e => setCustomerQuery(e.target.value)} /></label>
        <label>Customer<select name="customer" value={customer?.id ?? ""}
          onChange={e => setCustomer(customerOptions.find(item => item.id === e.target.value))}><option value="">Anonymous sale</option>
          {customerOptions.map(item => <option value={item.id} key={item.id}>{item.name} · {item.id.slice(0, 8)}</option>)}
        </select></label>
      </div>
      {customers.error && <p role="alert">{customers.error} <button type="button" onClick={customers.retry}>Retry customers</button></p>}
      {customers.data === undefined && !customers.error && <p role="status">Loading customer options…</p>}
      <label>Find product<input maxLength={100} value={productsQuery} onChange={e => setProductsQuery(e.target.value)} /></label>
      {products.error && <p role="alert">{products.error} <button type="button" onClick={products.retry}>Retry products</button></p>}
      {!products.data && !products.error && <p role="status">Loading products…</p>}
      {products.data?.length === 0 && <p>No active products match this search.</p>}
      {lines.map((line, i) => {
        const options = products.data ?? [];
        const choices = line.product && !options.some(item => item.id === line.product?.id) ? [line.product, ...options] : options;
        return <div key={line.key} className="filters order-line">
          <label>Product {i + 1}<select name={`line-product-${i}`} required value={line.product?.id || ""} onChange={e => {
            const product = choices.find(item => item.id === e.target.value);
            setLines(previous => previous.map(item => item.key === line.key ? { ...item, product } : item));
          }}><option value="">Choose a product</option>
            {choices.map(item => <option key={item.id} value={item.id}>{item.name} ({item.sku}) · {money(item.price_minor)}</option>)}
          </select></label>
          <label>Quantity {i + 1}<input name={`line-quantity-${i}`} type="number" required min={1} max={10000} step={1}
            value={line.quantity} onChange={e => {
              const quantity = e.target.value;
              setLines(previous => previous.map(item => item.key === line.key ? { ...item, quantity } : item));
            }} /></label>
          {lines.length > 1 && <button type="button" onClick={() => setLines(previous => previous.filter(item => item.key !== line.key))}>Remove line</button>}
        </div>;
      })}
      <div className="actions"><button type="button" disabled={lines.length >= 100}
        onClick={() => setLines(previous => [...previous, { key: uid(), quantity: "1" }])}>Add item</button></div>
      <p>Estimated total {money(lines.reduce((sum, item) => sum + (item.product?.price_minor ?? 0) * (Number(item.quantity) || 0), 0))}. Final prices are calculated when posted.</p>
    </Form>
  </article>;
}
