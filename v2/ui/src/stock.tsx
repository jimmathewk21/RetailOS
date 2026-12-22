import { useRef, useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { DataState, Pager, stamp, Table, uid, useData, value } from "./retail-shared";
import type { Movement, Product, Stock } from "./retail-shared";

export function StorePicker({ stores, id, choose }: { stores: Store[]; id: string; choose: (id: string) => void }) {
  return <label>Store<select value={id} onChange={event => choose(event.target.value)}>
    <option value="">Choose a store</option>
    {stores.map(store => <option value={store.id} key={store.id}>{store.name} ({store.code}){store.active ? "" : " · inactive"}</option>)}
  </select></label>;
}

export function Inventory({ stores, writable }: { stores: Store[]; writable: boolean }) {
  const [id, setId] = useState(stores.find(store => store.active)?.id ?? stores[0]?.id ?? "");
  const store = stores.find(item => item.id === id);
  return <><h1>Inventory</h1><StorePicker stores={stores} id={id} choose={setId} />
    {store ? <StockWorkspace key={id} store={store} writable={writable && Boolean(store.active)} />
      : <p>Choose an assigned store to view stock.</p>}</>;
}

function StockWorkspace({ store, writable }: { store: Store; writable: boolean }) {
  const path = `/stores/${store.id}/inventory`;
  const [search, setSearch] = useState("");
  const [productSearch, setProductSearch] = useState("");
  const [low, setLow] = useState(false);
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [historyProduct, setHistoryProduct] = useState<Stock>();
  const [notice, setNotice] = useState("");
  const [changeKind, setChangeKind] = useState("receipt");
  const [receiptForm, setReceiptForm] = useState(0);
  const retry = useRef<{ signature: string; id: string } | null>(null);
  const balances = useData<Stock[]>(path + "?" + new URLSearchParams({ q: search, low: String(low), offset: String(offset) }), revision);
  const historyQuery = new URLSearchParams({ offset: String(historyOffset), ...(historyProduct ? { product_id: historyProduct.product_id } : {}) });
  const history = useData<Movement[]>(path + "/movements?" + historyQuery, revision);
  const products = useData<Product[]>(writable ? "/products?active=true&q=" + encodeURIComponent(productSearch) : null);

  async function change(data: FormData) {
    const selection = { product_id: value(data, "product"), kind: value(data, "kind"),
      quantity: Number(data.get("quantity")), reason: value(data, "reason"), reference: value(data, "reference") };
    const signature = JSON.stringify(selection);
    if (retry.current?.signature !== signature) retry.current = { signature, id: uid() };
    const committed = await api<{ balance_after: number }>(path + "/movements", "POST",
      { ...selection, request_id: retry.current.id });
    retry.current = null;
    setHistoryOffset(0);
    setReceiptForm(receiptForm + 1);
    setRevision(revision + 1);
    setNotice(`Stock movement recorded. Balance after movement: ${committed.balance_after}.`);
  }

  return <>
    <article><h2>Stock balances</h2>
      <div className="filters">
        <label>Find in stock<input maxLength={100} value={search} onChange={e => { setSearch(e.target.value); setOffset(0); }} /></label>
        <label className="check"><input type="checkbox" checked={low} onChange={e => { setLow(e.target.checked); setOffset(0); }} /> Low stock only</label>
      </div>
      <DataState load={balances}>{stock => <><Table columns={["SKU", "Product", "On hand", "Low-stock threshold", "Status", "History"]}
        empty="No stock balances match this filter." records={stock.map(item => ({
          id: item.product_id, cells: [item.sku, item.name, item.quantity, item.threshold,
            item.active ? item.quantity <= item.threshold ? "Low stock" : "In stock" : "Inactive product",
            <button onClick={() => { setHistoryProduct(item); setHistoryOffset(0); }}>View history</button>],
        }))} /><Pager offset={offset} count={stock.length} change={setOffset} /></>}</DataState>
    </article>
    {writable && <article><h2>Receive or adjust stock</h2>
      <label>Find product<input maxLength={100} value={productSearch} onChange={e => setProductSearch(e.target.value)} /></label>
      <DataState load={products}>{items => items.length ? <>
        <Form key={receiptForm} submit="Record stock movement" onSave={change} message={notice}>
          <label>Product<select name="product" required defaultValue=""><option value="">Choose a product</option>
            {items.map(product => <option key={product.id} value={product.id}>{product.name} ({product.sku})</option>)}
          </select></label>
          <label>Movement type<select name="kind" value={changeKind} onChange={e => setChangeKind(e.target.value)}>
            <option value="receipt">Receipt</option><option value="opening">Opening stock</option><option value="adjustment">Adjustment</option>
          </select></label>
          <label>Quantity<input name="quantity" type="number" min={changeKind === "adjustment" ? -1000000 : 1} max={1000000} step={1} required /></label>
          <label>Reason<input name="reason" maxLength={100} required /></label>
          <label>Business reference<input name="reference" maxLength={100} required /></label>
        </Form>
        <h3>Low-stock threshold</h3>
        <Form submit="Save threshold" onSave={async data => {
          await api(path + "/" + value(data, "thresholdProduct") + "/threshold", "PUT", { threshold: Number(data.get("threshold")) });
          setRevision(revision + 1);
          setNotice("Low-stock threshold saved.");
        }}>
          <label>Threshold product<select name="thresholdProduct" required defaultValue=""><option value="">Choose a product</option>
            {items.map(product => <option key={product.id} value={product.id}>{product.name} ({product.sku})</option>)}
          </select></label>
          <label>Threshold<input name="threshold" type="number" min={0} max={1000000000} step={1} required /></label>
        </Form>
      </> : <p>No active products match this search.</p>}</DataState>
    </article>}
    <article><h2>{historyProduct ? `Stock history · ${historyProduct.name}` : "Stock history"}</h2>
      {historyProduct && <button onClick={() => { setHistoryProduct(undefined); setHistoryOffset(0); }}>Show all movements</button>}
      <DataState load={history}>{items => <><Table columns={["Time", "SKU", "Type", "Change", "After", "Reason", "Reference", "User"]}
        empty="No stock movements recorded." records={items.map(item => ({
          id: item.id, cells: [stamp(item.recorded_at), item.sku, item.kind, item.quantity, item.balance_after, item.reason, item.reference, item.username],
        }))} /><Pager offset={historyOffset} count={items.length} change={setHistoryOffset} /></>}</DataState>
    </article>
  </>;
}
