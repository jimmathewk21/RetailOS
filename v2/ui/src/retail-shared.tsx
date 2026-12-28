import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";

export type Product = { id: string; sku: string; name: string; category: string; price_minor: number; cost_minor?: number; active: number };
export type Customer = { id: string; name: string; active: number; contact?: string; registered_at?: string };
export type Stock = { product_id: string; sku: string; name: string; active: number; quantity: number; threshold: number };
export type Movement = { id: string; sku: string; name: string; kind: string; quantity: number; balance_after: number; reason: string; reference: string; username: string; recorded_at: string };
export type PaymentMethod = "cash" | "upi" | "card";
export type Order = { id: string; customer_name: string | null; total_minor: number; posted_at: string; username: string; reversal_id: string | null; reversal_reason: string | null; reversed_at: string | null; payment_method: PaymentMethod | null };
export type OrderDetail = Order & { items: { product_id: string; sku: string; name: string; quantity: number; price_minor: number; cost_minor?: number; total_minor: number }[] };

const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
export const money = (minor: number) => currency.format(minor / 100);
export const stamp = (value: string) => new Date(value.replace(" ", "T") + "Z").toLocaleString();
export const uid = () => crypto.randomUUID().replaceAll("-", "");
export const value = (data: FormData, key: string) => String(data.get(key) ?? "");

export function minor(value: string) {
  if (!/^\d{1,7}(\.\d{1,2})?$/.test(value)) throw new Error("Enter a rupee amount with up to two decimal places.");
  const [whole, decimal = ""] = value.split(".");
  const cents = Number(whole) * 100 + Number(decimal.padEnd(2, "0"));
  if (cents > 100_000_000) throw new Error("The maximum price is ₹10,00,000.00.");
  return cents;
}

export function useData<T>(url: string | null, revision = 0, refreshMs = 0) {
  const [loaded, setLoaded] = useState<{ url: string; revision: number; data?: T; error?: string }>();
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!url) return;
    let active = true;
    let busy = false;
    async function load() {
      if (busy || !url) return;
      busy = true;
      try {
        const data = await api<T>(url);
        if (active) setLoaded({ url, revision, data });
      } catch (err) {
        if (active) setLoaded({ url, revision, error: err instanceof Error ? err.message : "Could not load data." });
      } finally { busy = false; }
    }
    void load();
    const timer = refreshMs ? window.setInterval(load, refreshMs) : null;
    return () => { active = false; if (timer !== null) window.clearInterval(timer); };
  }, [url, revision, retry, refreshMs]);
  const result = loaded?.url === url && loaded?.revision === revision ? loaded : undefined;
  return { ...result, retry: () => { setLoaded(undefined); setRetry(retry + 1); } };
}

export function DataState<T>({ load, children }: { load: { data?: T; error?: string; retry: () => void }; children: (data: T) => ReactNode }) {
  if (load.error) return <div><p role="alert">{load.error}</p><button onClick={load.retry}>Try again</button></div>;
  return load.data === undefined ? <p role="status">Loading…</p> : children(load.data);
}

export function Table({ columns, records, empty }: { columns: string[]; records: { id: string; cells: ReactNode[] }[]; empty: string }) {
  if (!records.length) return <p>{empty}</p>;
  return <div className="table-wrap"><table><thead><tr>{columns.map(col => <th key={col} scope="col">{col}</th>)}</tr></thead>
    <tbody>{records.map(row => <tr key={row.id}>{row.cells.map((cell, index) => <td key={columns[index]}>{cell}</td>)}</tr>)}</tbody>
  </table></div>;
}

export function Pager({ offset, count, change }: { offset: number; count: number; change: (next: number) => void }) {
  return <div className="actions">
    {offset > 0 && <button onClick={() => change(offset - 100)}>Previous</button>}
    {count === 100 && <button onClick={() => change(offset + 100)}>Next</button>}
  </div>;
}
