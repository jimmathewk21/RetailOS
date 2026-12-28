import { useEffect, useRef, useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import type { Store } from "./api";
import { DataState, Pager, stamp, Table, uid, useData, value } from "./retail-shared";
import type { Movement, Product, Stock } from "./retail-shared";

type Balance = Stock & { category: string; stock_status: "in" | "low" | "out" };
type BalanceDetail = Omit<Balance, "stock_status"> & {
  movement_count: number; ledger_quantity: number; last_movement_at: string | null;
};
type InventorySnapshot = {
  summary: { balances: number; units: number; low: number; out_of_stock: number; checked_at: string };
  categories: string[]; total: number; balances: Balance[];
};
const pageSize = 25;
const count = (quantity: number) => quantity.toLocaleString("en-IN");
const initialFilters = { q: "", category: "", status: "all", sort: "sku" };

export function StorePicker({ stores, id, choose }: { stores: Store[]; id: string; choose: (id: string) => void }) {
  return <label>Store<select name="store" value={id} onChange={event => choose(event.target.value)}>
    <option value="">Choose a store</option>
    {stores.map(store => <option value={store.id} key={store.id}>{store.name} ({store.code}){store.active ? "" : " · inactive"}</option>)}
  </select></label>;
}

export function Inventory({ stores, writable, network = false }: { stores: Store[]; writable: boolean; network?: boolean }) {
  const [id, setId] = useState(stores.find(store => store.active)?.id ?? stores[0]?.id ?? "");
  const store = stores.find(item => item.id === id);
  return <div className="operations-workspace">
    <header className="workspace-banner">
      <div><h1>Inventory</h1><p>Stock balances, receipts and movement history by store.</p></div>
      {stores.length > 0 && <StorePicker stores={stores} id={id} choose={setId} />}
    </header>
    {store ? <StockWorkspace key={id} store={store} writable={writable && Boolean(store.active)} network={network} />
      : <article><p>{stores.length ? "Choose a store to view stock." : "No stores are available to this account."}</p></article>}
  </div>;
}

function StockWorkspace({ store, writable, network }: { store: Store; writable: boolean; network: boolean }) {
  const path = `/stores/${store.id}/inventory`;
  const [filters, setFilters] = useState(initialFilters);
  const [categories, setCategories] = useState<string[]>([]);
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Balance>();
  const [notice, setNotice] = useState("");
  const query = new URLSearchParams({ ...filters, offset: String(offset), limit: String(pageSize) });
  const snapshot = useData<InventorySnapshot>(path + "/workspace?" + query, revision);
  const filtersKey = JSON.stringify(filters);

  function apply(next: typeof filters) {
    setCategories(snapshot.data?.categories ?? categories);
    setOffset(0);
    setFilters(next);
  }

  return <>
    <article className="inventory-overview">
      <div className="workspace-heading"><div><h2>Stock overview</h2><p>{store.name} · {store.code}</p></div>
        <button className="button-secondary" onClick={() => setRevision(v => v + 1)}>Refresh balances</button></div>
      <DataState load={snapshot}>{({ summary }) => <>
        <dl className="dashboard-metrics inventory-metrics">
          <div><dt>SKU balances</dt><dd>{count(summary.balances)}</dd></div>
          <div><dt>Units on hand</dt><dd>{count(summary.units)}</dd></div>
          <div><dt>Low stock</dt><dd className="stock-low-text">{count(summary.low)}</dd></div>
          <div><dt>Out of stock</dt><dd className="stock-out-text">{count(summary.out_of_stock)}</dd></div>
        </dl>
        <p className="inventory-freshness"><span className="status-dot" aria-hidden="true" />Operational ledger · Checked {stamp(summary.checked_at)}</p>
      </>}</DataState>
      {writable && <StockActions path={path} network={network} saved={message => {
        setRevision(v => v + 1);
        setNotice(message);
      }} />}
      {notice && <p className="inventory-freshness" role="status">{notice}</p>}
    </article>
    <article className="inventory-balances">
      <div className="workspace-heading"><div><h2>Stock balances</h2><p>Low stock includes positive balances at or below the threshold.</p></div></div>
      <Form key={filtersKey} submit="Apply stock filters" onSave={async data => apply({
        q: value(data, "q").trim(), category: value(data, "category"),
        status: value(data, "stockStatus"), sort: value(data, "sort"),
      })}>
        <div className="bi-filters">
          <label>Find in stock<input name="q" type="search" placeholder="SKU or product name" maxLength={100} defaultValue={filters.q} /></label>
          <label>Category<select name="category" defaultValue={filters.category}><option value="">All categories</option>
            {(snapshot.data?.categories ?? categories).map(category => <option key={category}>{category}</option>)}
          </select></label>
          <label>Stock status<select name="stockStatus" defaultValue={filters.status}><option value="all">All statuses</option>
            <option value="in">In stock</option><option value="low">Low stock</option><option value="out">Out of stock</option>
          </select></label>
          <label>Sort by<select name="sort" defaultValue={filters.sort}>
            <option value="sku">SKU</option><option value="name">Product name</option>
            <option value="quantity_asc">Quantity, lowest first</option><option value="quantity_desc">Quantity, highest first</option>
          </select></label>
        </div>
      </Form>
      {filtersKey !== JSON.stringify(initialFilters) && <button className="button-secondary" onClick={() => apply(initialFilters)}>Clear stock filters</button>}
      {snapshot.data && <>
        <Table columns={["SKU", "Product", "On hand", "Threshold", "Stock status", "Details"]}
          empty={snapshot.data.summary.balances ? "No stock balances match these filters." : "No stock balances recorded for this store."}
          records={snapshot.data.balances.map(item => ({
            id: item.product_id,
            cells: [item.sku, <span className="stock-product"><strong>{item.name}</strong><small>{item.category}{item.active ? "" : " · Inactive"}</small></span>,
              count(item.quantity), count(item.threshold), <StockBadge status={item.stock_status} />,
              <button className="button-secondary" aria-label={`View stock details for ${item.name} (${item.sku})`} onClick={() => setSelected(item)}>View details</button>],
          }))} />
        {snapshot.data.total > 0 && <div className="workspace-heading table-footer">
          <p>Showing {offset + 1}–{Math.min(offset + pageSize, snapshot.data.total)} of {count(snapshot.data.total)} balances</p>
          <div className="actions"><button className="button-secondary" disabled={offset === 0} onClick={() => setOffset(offset - pageSize)}>Previous page</button>
            <button className="button-secondary" disabled={offset + pageSize >= snapshot.data.total} onClick={() => setOffset(offset + pageSize)}>Next page</button></div>
        </div>}
      </>}
    </article>
    <article><h2>Stock history</h2><p>Latest recorded movements at {store.name}.</p>
      <MovementHistory path={path} key={revision} revision={revision} /></article>
    {selected && <StockDetails path={path} store={store} product={selected} revision={revision} close={() => setSelected(undefined)} />}
  </>;
}

function StockBadge({ status }: { status: Balance["stock_status"] }) {
  return <span className={`stock-badge stock-${status}`}>{{ in: "In stock", low: "Low stock", out: "Out of stock" }[status]}</span>;
}

function StockDetails({ path, store, product, revision, close }: {
  path: string; store: Store; product: Balance; revision: number; close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const { product_id: id } = product;
  const detail = useData<BalanceDetail>(path + "/workspace/" + id, revision);
  useEffect(() => { dialog.current?.showModal(); }, []);
  return <dialog ref={dialog} aria-labelledby="stock-detail-title" onClose={close} className="stock-dialog">
    <div className="workspace-heading"><div><h2 id="stock-detail-title">{product.name}</h2><p>{product.sku} · {product.category} · {store.name}</p></div>
      <form method="dialog"><button className="button-secondary" autoFocus>Close details</button></form></div>
    <DataState load={detail}>{row => <>
      <dl className="bi-cards">
        <div><dt>Units on hand</dt><dd>{count(row.quantity)}</dd></div>
        <div><dt>Low-stock threshold</dt><dd>{count(row.threshold)}</dd></div>
        <div><dt>Ledger total</dt><dd>{count(row.ledger_quantity)}</dd></div>
        <div><dt>Recorded movements</dt><dd>{count(row.movement_count)}</dd></div>
      </dl>
      <p className={row.quantity === row.ledger_quantity ? "inventory-freshness" : "bi-notice"}>
        {row.quantity === row.ledger_quantity ? "Ledger total matches the recorded balance." : "Ledger total differs from the recorded balance."}
        {row.last_movement_at && <> Last movement {stamp(row.last_movement_at)}.</>}
      </p>
    </>}</DataState>
    <h3>Product movement history</h3>
    <MovementHistory path={path} product={id} revision={revision} />
  </dialog>;
}

function MovementHistory({ path, product, revision }: { path: string; product?: string; revision: number }) {
  const [offset, setOffset] = useState(0);
  const query = new URLSearchParams({ offset: String(offset), ...(product ? { product_id: product } : {}) });
  const history = useData<Movement[]>(path + "/movements?" + query, revision);
  return <DataState load={history}>{items => <>
    <Table columns={["Time", "SKU", "Type", "Change", "After", "Reason", "Reference", "User"]}
      empty="No stock movements recorded." records={items.map(item => ({
        id: item.id, cells: [stamp(item.recorded_at), item.sku, item.kind.replaceAll("_", " "),
          item.quantity > 0 ? "+" + count(item.quantity) : count(item.quantity),
          count(item.balance_after), item.reason, item.reference, item.username],
      }))} />
    <Pager offset={offset} count={items.length} change={setOffset} />
  </>}</DataState>;
}

function StockActions({ path, saved, network }: { path: string; saved: (message: string) => void; network: boolean }) {
  const [productSearch, setProductSearch] = useState("");
  const [changeKind, setChangeKind] = useState("receipt");
  const [receiptForm, setReceiptForm] = useState(0);
  const retry = useRef<{ signature: string; id: string } | null>(null);
  const products = useData<Product[]>("/products?active=true&q=" + encodeURIComponent(productSearch));

  async function change(data: FormData) {
    const selection = { product_id: value(data, "product"), kind: value(data, "kind"),
      quantity: Number(data.get("quantity")), reason: value(data, "reason"), reference: value(data, "reference") };
    const signature = JSON.stringify(selection);
    if (retry.current?.signature !== signature) retry.current = { signature, id: uid() };
    const committed = await api<{ balance_after: number }>(path + "/movements", "POST",
      { ...selection, request_id: retry.current.id });
    retry.current = null;
    setReceiptForm(v => v + 1);
    saved(`Stock movement recorded. Balance after movement: ${committed.balance_after}.`);
  }

  return <details className="stock-actions"><summary>Receive or adjust stock</summary>
    <label>Find active product<input type="search" maxLength={100} value={productSearch} onChange={e => setProductSearch(e.target.value)} /></label>
    <DataState load={products}>{items => items.length ? <>
      <Form key={receiptForm} submit="Record stock movement" onSave={change}>
        <div className="bi-filters">
          <ProductSelect name="product" label="Product" items={items} />
          <label>Movement type<select name="kind" value={changeKind} onChange={e => setChangeKind(e.target.value)}>
            <option value="receipt">Receipt</option>{!network && <option value="opening">Opening stock</option>}<option value="adjustment">Adjustment</option>
          </select></label>
          <label>Quantity<input name="quantity" type="number" min={changeKind === "adjustment" ? -1000000 : 1} max={1000000} step={1} required /></label>
          <label>Reason<input name="reason" maxLength={100} required /></label>
          <label>Business reference<input name="reference" maxLength={100} required /></label>
        </div>
      </Form>
      {!network && <><h3>Low-stock threshold</h3>
      <Form submit="Save threshold" onSave={async data => {
        await api(path + "/" + value(data, "thresholdProduct") + "/threshold", "PUT", { threshold: Number(data.get("threshold")) });
        saved("Low-stock threshold saved.");
      }}>
        <div className="bi-filters">
          <ProductSelect name="thresholdProduct" label="Threshold product" items={items} />
          <label>Threshold<input name="threshold" type="number" min={0} max={1000000000} step={1} required /></label>
        </div>
      </Form></>}
    </> : <p>No active products match this search.</p>}</DataState>
  </details>;
}

function ProductSelect({ name, label, items }: { name: string; label: string; items: Product[] }) {
  return <label>{label}<select name={name} required defaultValue=""><option value="">Choose a product</option>
    {items.map(product => <option key={product.id} value={product.id}>{product.name} ({product.sku})</option>)}
  </select></label>;
}
