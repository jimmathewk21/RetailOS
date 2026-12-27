import { useEffect, useRef, useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { Cashier } from "./pos-cart";
import { paymentName, ReceiptPreview } from "./pos-receipt";
import type { Receipt } from "./pos-receipt";
import { DataState, money, Pager, stamp, Table, useData, value } from "./retail-shared";
import type { Order, OrderDetail } from "./retail-shared";
import { StorePicker } from "./stock";

type Access = { canPost: boolean; canReverse: boolean; sandbox: boolean; network: boolean; userId: string };

export function Orders({ stores, ...access }: Access & { stores: Store[] }) {
  const [id, setId] = useState(stores.find(store => store.active)?.id ?? stores[0]?.id ?? "");
  const store = stores.find(item => item.id === id);
  return <div className="operations-workspace">
    <header className="workspace-banner"><div><h1>Point of sale</h1><p>Checkout, receipts and order history.</p></div>
      {stores.length > 0 && <StorePicker stores={stores} id={id} choose={setId} />}</header>
    {store ? <OrderWorkspace key={id} store={store} {...access} canPost={access.canPost && Boolean(store.active)} />
      : <article><p>Choose an assigned store to view sales.</p></article>}
  </div>;
}

function OrderWorkspace({ store, canPost, canReverse, sandbox, network, userId }: Access & { store: Store }) {
  const [creating, setCreating] = useState(canPost);
  const [selected, setSelected] = useState("");
  const [notice, setNotice] = useState("");
  const [receipt, setReceipt] = useState<Receipt>();
  const [revision, setRevision] = useState(0);
  const path = `/stores/${store.id}`;
  const orders = path + "/orders";
  const pos = path + "/pos";
  const showHistory = !creating || !canPost;
  return <>
    {canPost && <nav className="bi-tabs pos-tabs" aria-label="Sales views">
      <button aria-current={!showHistory ? "page" : undefined} onClick={() => setCreating(true)}>Checkout</button>
      <button aria-current={showHistory ? "page" : undefined} onClick={() => setCreating(false)}>Order history</button>
    </nav>}
    {notice && <p role="status" className="pos-feedback">{notice}</p>}
    {canPost && <div hidden={showHistory}>
      <Cashier path={pos} guestOnly={network} storageKey={`retailos-checkout-${userId}-${store.id}`} posted={result => {
        setNotice("Sale posted. Payment recorded.");
        setSelected(result.id);
        setReceipt(result);
        setRevision(v => v + 1);
      }} />
    </div>}
    {showHistory && selected && <OrderReview key={selected} path={orders} pos={pos} selected={selected} revision={revision}
      canReverse={canReverse} preview={setReceipt} close={() => setSelected("")} reversed={() => {
        setNotice("Order reversed and stock restored.");
        setRevision(v => v + 1);
      }} />}
    {showHistory && <OrderHistory path={orders} revision={revision} guestOnly={network} open={id => { setSelected(id); setNotice(""); }} />}
    {receipt && <ReceiptPreview receipt={receipt} sandbox={sandbox} close={() => setReceipt(undefined)} />}
  </>;
}

const emptyFilters = { q: "", start: "", end: "", customer: "", payment: "", reversed: "" };

function OrderHistory({ path, revision, guestOnly, open }: { path: string; revision: number; guestOnly: boolean; open: (id: string) => void }) {
  const [filters, setFilters] = useState(emptyFilters);
  const [offset, setOffset] = useState(0);
  const query = new URLSearchParams(Object.entries({ ...filters, offset: String(offset) }).filter(([, text]) => text));
  const history = useData<Order[]>(path + "?" + query, revision);
  return <article className="pos-history">
    <h2>Order history</h2>
    <Form key={JSON.stringify(filters)} submit="Apply history filters" onSave={async data => {
      const next = { q: value(data, "q").trim(), start: value(data, "start"), end: value(data, "end"),
        customer: value(data, "customer").trim(), payment: value(data, "payment"), reversed: value(data, "reversed") };
      if (next.start && next.end && next.start > next.end) throw new Error("The start date must be on or before the end date.");
      setFilters(next);
      setOffset(0);
    }}>
      <div className="bi-filters">
        <label>Order identifier<input type="search" name="q" maxLength={100} defaultValue={filters.q} /></label>
        {!guestOnly && <label>Customer<input type="search" name="customer" maxLength={100} defaultValue={filters.customer} /></label>}
        <label>Start date (UTC)<input type="date" name="start" defaultValue={filters.start} /></label>
        <label>End date (UTC)<input type="date" name="end" defaultValue={filters.end} /></label>
        <label>Payment method<select name="payment" defaultValue={filters.payment}>
          <option value="">All payments</option><option value="cash">Cash</option><option value="upi">UPI</option>
          <option value="card">Card</option><option value="unrecorded">Not recorded</option>
        </select></label>
        <label>Status<select name="reversed" defaultValue={filters.reversed}>
          <option value="">All statuses</option><option value="false">Posted</option><option value="true">Reversed</option>
        </select></label>
      </div>
    </Form>
    <DataState load={history}>{items => <><Table columns={["Order", "Time", "Customer", "Payment", "Total", "Status"]}
      empty="No orders match these filters." records={items.map(order => ({ id: order.id, cells: [
        <button className="button-secondary" aria-label={"View order " + order.id} onClick={() => open(order.id)}>{order.id.slice(0, 8)}</button>,
        stamp(order.posted_at), order.customer_name ?? "Guest sale",
        order.payment_method ? paymentName[order.payment_method] : "Not recorded", money(order.total_minor),
        <span className={`stock-badge ${order.reversal_id ? "stock-low" : "stock-in"}`}>{order.reversal_id ? "Reversed" : "Posted"}</span>,
      ] }))} /><Pager offset={offset} count={items.length} change={setOffset} /></>}</DataState>
  </article>;
}

function OrderReview({ path, pos, selected, revision, canReverse, preview, close, reversed }: {
  path: string; pos: string; selected: string; revision: number; canReverse: boolean;
  preview: (receipt: Receipt) => void; close: () => void; reversed: () => void;
}) {
  const order = useData<OrderDetail>(path + "/" + selected, revision);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  return <article className="pos-order-details">
    <div className="workspace-heading"><h2 ref={heading} tabIndex={-1}>Order details</h2><button className="button-secondary" onClick={close}>Close details</button></div>
    <DataState load={order}>{details => {
      const showCost = details.items.some(line => line.cost_minor !== undefined);
      return <>
        <p className="wrap-id">{details.id}</p>
        <dl><div><dt>Status</dt><dd>{details.reversal_id ? "Reversed" : "Posted"}</dd></div>
          <div><dt>Customer</dt><dd>{details.customer_name ?? "Guest sale"}</dd></div>
          <div><dt>Posted</dt><dd>{stamp(details.posted_at)} · {details.username}</dd></div>
          <div><dt>Order total</dt><dd>{money(details.total_minor)}</dd></div>
          <div><dt>Payment</dt><dd>{details.payment_method ? paymentName[details.payment_method] : "Not recorded"}</dd></div>
          {details.reversed_at && <div><dt>Reversed</dt><dd>{stamp(details.reversed_at)} · {details.reversal_reason}</dd></div>}</dl>
        <Table columns={["SKU", "Product", "Quantity", "Unit price", ...(showCost ? ["Unit cost"] : []), "Line total"]}
          empty="No order items." records={details.items.map(line => ({ id: line.product_id,
            cells: [line.sku, line.name, line.quantity, money(line.price_minor),
              ...(showCost ? [line.cost_minor != null ? money(line.cost_minor) : "—"] : []), money(line.total_minor)],
          }))} />
        <Form submit="View receipt" onSave={async () => { preview(await api<Receipt>(pos + "/receipts/" + selected)); }} />
        {canReverse && !details.reversal_id && <details className="stock-actions">
          <summary>Reverse entire sale</summary>
          <p>Reversal restores the original quantities and offsets the recorded sale. Handle any payment refund separately.</p>
          <Form submit="Reverse posted order" onSave={async data => {
            await api(path + "/" + selected + "/reverse", "POST", { reason: value(data, "reversalReason") });
            reversed();
          }}>
            <label>Reversal reason<input name="reversalReason" required maxLength={100} /></label>
            <label className="check"><input name="confirmReversal" type="checkbox" required /> Restore stock and reverse this entire sale.</label>
          </Form>
        </details>}
      </>;
    }}</DataState>
  </article>;
}
