import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Form } from "./accounts";
import { api, ApiError } from "./api";
import { DataState, money, uid, useData, value } from "./retail-shared";
import type { Customer, PaymentMethod } from "./retail-shared";
import { paymentName } from "./pos-receipt";
import type { QuotedLine, Receipt } from "./pos-receipt";

type Product = { id: string; sku: string; name: string; category: string; price_minor: number; available: number; threshold: number };
type Catalog = { items: Product[]; categories: string[]; total: number };
type CartLine = { product: Product; quantity: string };
type Quote = { items: QuotedLine[]; total_minor: number };
type Checkout = {
  items: { product_id: string; quantity: number; expected_price_minor: number }[];
  request_id: string;
  customer_id: string | null;
  payment: { method: PaymentMethod; tendered_minor?: number; reference?: string; externally_confirmed?: boolean };
};
type PendingSale = { checkout: Checkout; cart: CartLine[]; customer?: Customer };

function cashMinor(amount: string) {
  if (!/^\d{1,13}(\.\d{1,2})?$/.test(amount)) return null;
  const [rupees, paise = ""] = amount.split(".");
  const result = Number(rupees) * 100 + Number(paise.padEnd(2, "0"));
  return result <= 100_000_000_000_000 ? result : null;
}

function availability(product: Product) {
  if (!product.available) return <span className="stock-badge stock-out">Out of stock</span>;
  if (product.available <= product.threshold) return <span className="stock-badge stock-low">Low · {product.available} available</span>;
  return <span className="stock-badge stock-in">{product.available} available</span>;
}

export function Cashier({ path, storageKey, posted, guestOnly }: {
  path: string; storageKey: string; posted: (receipt: Receipt) => void; guestOnly: boolean;
}) {
  const [saved] = useState<PendingSale | null>(() => {
    const stored = sessionStorage.getItem(storageKey);
    return stored ? JSON.parse(stored) : null;
  });
  const [cart, setCart] = useState<CartLine[]>(saved?.cart ?? []);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [customerSearch, setCustomerSearch] = useState("");
  const [customer, setCustomer] = useState<Customer | undefined>(saved?.customer);
  const [quote, setQuote] = useState<Quote>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [clearing, setClearing] = useState(false);
  const [pending, setPending] = useState<Checkout | null>(saved?.checkout ?? null);
  const submitting = useRef(false);
  const scanning = useRef(false);
  const [busy, setBusy] = useState(false);
  const [scanningSku, setScanningSku] = useState(false);
  const searchInput = useRef<HTMLInputElement>(null);
  const catalog = useData<Catalog>(path + "/products?" + new URLSearchParams({ q: search.trim(), category, offset: String(offset) }), revision);
  const customers = useData<Customer[]>(guestOnly ? null : "/customers?active=true&q=" + encodeURIComponent(customerSearch));
  const customerChoices = customers.data ?? [];
  const choices = customer && !customerChoices.some(choice => choice.id === customer.id) ? [customer, ...customerChoices] : customerChoices;
  // Keep filters available while loading a replacement product page.
  const categories = useRef<string[]>([]);
  useEffect(() => {
    if (catalog.data) categories.current = catalog.data.categories;
  }, [catalog.data]);

  function add(product: Product) {
    if (!product.available) { setError(product.name + " is out of stock."); return; }
    const existing = cart.find(line => line.product.id === product.id);
    const next = (Number(existing?.quantity) || 0) + 1;
    if (next > Math.min(10000, product.available) || (!existing && cart.length >= 100)) {
      setError("The cart would exceed the available stock or maximum line count.");
      return;
    }
    setCart(existing ? cart.map(line => line === existing ? { product, quantity: String(next) } : line)
      : [...cart, { product, quantity: "1" }]);
    setError("");
    setNotice(product.name + " added to cart.");
  }

  async function scan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || quote || busy || scanning.current) return;
    const sku = search.trim();
    if (!sku) return;
    scanning.current = true;
    setScanningSku(true);
    try {
      const found = await api<Catalog>(path + "/products?" + new URLSearchParams({ q: sku, exact: "true" }));
      if (!found.items.length) throw new Error("No active SKU matches that entry. Use the search results to choose a product.");
      add(found.items[0]);
      setSearch("");
      setOffset(0);
    } catch (err) { setError(err instanceof Error ? err.message : "SKU lookup failed."); }
    finally {
      scanning.current = false;
      setScanningSku(false);
      requestAnimationFrame(() => searchInput.current?.focus());
    }
  }

  async function submit(attempt: Checkout) {
    if (submitting.current) return;
    // Store the exact request before the first submission, including during session expiry.
    sessionStorage.setItem(storageKey, JSON.stringify({ checkout: attempt, cart, customer }));
    submitting.current = true;
    setBusy(true);
    setError("");
    setPending(attempt);
    setQuote(undefined);
    try {
      const result = await api<Receipt>(path + "/checkout", "POST", attempt);
      sessionStorage.removeItem(storageKey);
      setPending(null);
      setCart([]);
      setCustomer(undefined);
      setCustomerSearch("");
      setNotice("");
      setRevision(v => v + 1);
      posted(result);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Checkout failed.";
      if (err instanceof ApiError && [409, 422].includes(err.status) && !message.startsWith("This checkout ID")) {
        sessionStorage.removeItem(storageKey);
        setPending(null);
        setRevision(v => v + 1);
        setError(message);
      } else {
        setError(message + " Retry this checkout to confirm its result before starting another sale.");
      }
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  const validQuantity = (quantity: string) => /^\d+$/.test(quantity) && Number(quantity) >= 1 && Number(quantity) <= 10000;
  const estimated = cart.reduce((total, line) => total + line.product.price_minor * (validQuantity(line.quantity) ? Number(line.quantity) : 0), 0);
  const valid = cart.length > 0 && cart.every(line => validQuantity(line.quantity));
  return <>
    {pending ? <article className="pos-pending" aria-busy={busy}>
      <h2>{busy ? "Confirming checkout" : "Checkout needs confirmation"}</h2>
      <p>Retry uses the original checkout ID and payment details. The cart will clear after RetailOS confirms the sale.</p>
      {error && <p role="alert">{error}</p>}
      <button disabled={busy} onClick={() => { void submit(pending); }}>Retry same checkout</button>
    </article> : <fieldset className="pos-layout" disabled={busy || scanningSku} aria-label="Cashier workspace">
      <article className="pos-products">
        <div className="workspace-heading"><div><h2>Products</h2><p>Scan a known SKU or search by product name.</p></div>
          <button className="button-secondary" onClick={() => setRevision(v => v + 1)}>Refresh stock</button></div>
        <form className="pos-search" onSubmit={scan}>
          <label>Search products or scan SKU<input ref={searchInput} name="skuSearch" type="search" value={search}
            autoComplete="off" maxLength={100} onChange={event => { setSearch(event.target.value); setOffset(0); }}
            onKeyDown={event => {
              if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }} /></label>
          <button className="button-secondary" type="submit">{scanningSku ? "Looking up SKU…" : "Add exact SKU"}</button>
        </form>
        <label>Category<select name="posCategory" value={category} onChange={event => { setCategory(event.target.value); setOffset(0); }}>
          <option value="">All categories</option>
          {(catalog.data?.categories ?? categories.current).map(item => <option key={item}>{item}</option>)}
        </select></label>
        {notice && <p className="pos-feedback" role="status">{notice}</p>}
        <DataState load={catalog}>{page => <>
          <div className="pos-product-list">
            {page.items.map(product => <div className="pos-product" key={product.id}>
              <span className="stock-product"><strong>{product.name}</strong><small>{product.sku} · {product.category}</small></span>
              <div className="pos-product-price"><strong>{money(product.price_minor)}</strong>{availability(product)}</div>
              <button type="button" className="button-secondary" disabled={product.available === 0}
                aria-label={"Add " + product.name} onClick={() => add(product)}>Add</button>
            </div>)}
          </div>
          {!page.items.length && <p>No active products match these filters.</p>}
          {page.total > 24 && <div className="workspace-heading table-footer"><p>{offset + 1}–{Math.min(offset + 24, page.total)} of {page.total}</p>
            <div className="actions">
              <button className="button-secondary" disabled={!offset} onClick={() => setOffset(offset - 24)}>Previous products</button>
              <button className="button-secondary" disabled={offset + 24 >= page.total} onClick={() => setOffset(offset + 24)}>Next products</button>
            </div></div>}
        </>}</DataState>
      </article>
      <article className="pos-cart">
        <div className="workspace-heading"><div><h2>Cart</h2><p>{cart.length} product {cart.length === 1 ? "line" : "lines"}</p></div>
          {cart.length > 0 && <button className="button-secondary" onClick={() => setClearing(!clearing)}>Clear cart</button>}</div>
        {clearing && <div className="bi-notice"><p>Remove all products and the selected customer?</p>
          <div className="actions"><button onClick={() => {
            setCart([]); setCustomer(undefined); setCustomerSearch(""); setClearing(false); setNotice(""); setError(""); searchInput.current?.focus();
          }}>Clear all</button><button className="button-secondary" onClick={() => setClearing(false)}>Keep cart</button></div></div>}
        {!cart.length && <p>Add a product to begin checkout.</p>}
        {cart.map(line => <div className="pos-cart-line" key={line.product.id}>
          <div><strong>{line.product.name}</strong><p>{money(line.product.price_minor)} per unit</p></div>
          <label><span>Quantity</span><input type="number" min={1} max={10000} step={1} required
            aria-label={"Quantity for " + line.product.name} value={line.quantity} onChange={event => {
              const quantity = event.currentTarget.value;
              setCart(v => v.map(item => item.product.id === line.product.id ? { ...item, quantity } : item));
            }} /></label>
          <strong>{validQuantity(line.quantity) ? money(line.product.price_minor * Number(line.quantity)) : "—"}</strong>
          <button type="button" className="button-secondary" aria-label={"Remove " + line.product.name}
            onClick={() => setCart(v => v.filter(item => item.product.id !== line.product.id))}>Remove</button>
          {Number(line.quantity) > (catalog.data?.items.find(product => product.id === line.product.id)?.available ?? line.product.available)
            && <p className="pos-stock-warning">Quantity exceeds the last checked stock.</p>}
        </div>)}
        {guestOnly ? <p>Guest sale</p> : <div className="pos-customers">
          <label>Find customer<input type="search" maxLength={100} value={customerSearch}
            onChange={event => setCustomerSearch(event.target.value)} /></label>
          <label>Customer<select value={customer?.id ?? ""} name="posCustomer"
            onChange={event => setCustomer(choices.find(item => item.id === event.target.value))}>
            <option value="">Guest sale</option>
            {choices.map(choice => <option key={choice.id} value={choice.id}>{choice.name} · {choice.id.slice(0, 8)}</option>)}
          </select></label>
        </div>}
        {customers.error && <p role="alert">{customers.error} <button onClick={customers.retry}>Retry customers</button></p>}
        <dl className="pos-total"><div><dt>Estimated subtotal</dt><dd>{money(estimated)}</dd></div></dl>
        {error && <p role="alert">{error}</p>}
        <button disabled={!valid || busy} onClick={async () => {
          setBusy(true);
          setError("");
          try {
            const checked = await api<Quote>(path + "/quote", "POST", {
              items: cart.map(line => ({ product_id: line.product.id, quantity: Number(line.quantity) })),
            });
            setCart(v => v.map(line => {
              const item = checked.items.find(item => item.product_id === line.product.id);
              return item ? { ...line, product: { ...line.product, price_minor: item.price_minor } } : line;
            }));
            setQuote(checked);
          } catch (err) { setError(err instanceof Error ? err.message : "Could not check this cart."); }
          finally { setBusy(false); }
        }}>{busy ? "Checking stock and prices…" : "Review checkout"}</button>
      </article>
    </fieldset>}
    {quote && <CheckoutDialog quote={quote} customer={customer?.name} close={() => setQuote(undefined)}
      pay={payment => submit({
        request_id: uid(), customer_id: customer?.id ?? null, payment,
        items: quote.items.map(line => ({ product_id: line.product_id, quantity: line.quantity, expected_price_minor: line.price_minor })),
      })} />}
  </>;
}

function CheckoutDialog({ quote, customer, close, pay }: {
  quote: Quote; customer?: string; close: () => void; pay: (payment: Checkout["payment"]) => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [method, setMethod] = useState<PaymentMethod>("cash");
  const [cash, setCash] = useState((quote.total_minor / 100).toFixed(2));
  const tender = cashMinor(cash);
  useEffect(() => { dialog.current?.showModal(); }, []);
  return <dialog ref={dialog} className="stock-dialog pos-checkout" aria-labelledby="checkout-title" onClose={close}>
    <div className="workspace-heading"><div><h2 id="checkout-title">Review checkout</h2><p>{customer ?? "Guest sale"} · {quote.items.length} product lines</p></div>
      <form method="dialog"><button className="button-secondary">Back to cart</button></form></div>
    <dl className="pos-total"><div><dt>Payable amount · checked by RetailOS</dt><dd>{money(quote.total_minor)}</dd></div></dl>
    <Form submit="Complete checkout" onSave={async data => {
      if (method === "cash") {
        if (tender === null || tender < quote.total_minor) throw new Error("Enter an amount that covers the payable total.");
        await pay({ method, tendered_minor: tender });
      } else {
        const reference = value(data, "paymentReference").trim();
        if (reference && (!/^[A-Za-z][A-Za-z0-9_-]{1,23}$/.test(reference) || (reference.match(/\d/g)?.length ?? 0) > 8)) {
          throw new Error("Use a short register reference starting with a letter and at most eight digits.");
        }
        await pay({ method, externally_confirmed: data.get("externalConfirmed") === "on", ...(reference ? { reference } : {}) });
      }
    }}>
      <label>Payment method<select name="paymentMethod" value={method} onChange={event => setMethod(event.target.value as PaymentMethod)}>
        {Object.entries(paymentName).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      {method === "cash" ? <>
        <label>Cash tendered (₹)<input name="cashTendered" inputMode="decimal" value={cash}
          onChange={event => setCash(event.target.value)} required /></label>
        <p>Change due {tender != null && tender >= quote.total_minor ? money(tender - quote.total_minor) : "—"}</p>
      </> : <>
        <p>Record payment after confirming it on the external terminal or app.</p>
        <label>Register reference (optional)<input name="paymentReference" maxLength={24} autoComplete="off" /></label>
        <label className="check"><input name="externalConfirmed" type="checkbox" required /> I confirmed the payment externally.</label>
      </>}
    </Form>
  </dialog>;
}
