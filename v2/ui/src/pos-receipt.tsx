import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { money, stamp, Table } from "./retail-shared";
import type { PaymentMethod } from "./retail-shared";

export type QuotedLine = {
  product_id: string; sku: string; name: string; quantity: number; price_minor: number; total_minor: number;
};
export type Receipt = {
  id: string; posted_at: string; total_minor: number; cashier: string; store_name: string; store_code: string;
  reversal_id: string | null; reversed_at: string | null; items: QuotedLine[];
  payment: { method: PaymentMethod; amount_minor: number; tendered_minor: number | null;
    change_minor: number | null; reference: string | null } | null;
};
export const paymentName = { cash: "Cash", upi: "UPI", card: "Card" };

export function ReceiptPreview({ receipt, sandbox, close }: { receipt: Receipt; sandbox: boolean; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  const payment = receipt.payment;
  return createPortal(<dialog ref={dialog} className="stock-dialog pos-receipt" aria-labelledby="receipt-title" onClose={close}>
    <header className="workspace-heading"><div><h2 id="receipt-title">Receipt preview</h2><p>{receipt.store_name} · {receipt.store_code}</p></div>
      <div className="actions receipt-controls">
        <button type="button" className="button-secondary" autoFocus onClick={() => window.print()}>Print receipt</button>
        <button type="button" className="button-secondary" onClick={close}>Close receipt</button>
      </div>
    </header>
    {sandbox && <p className="bi-notice receipt-sandbox">Synthetic sandbox · test receipt</p>}
    {receipt.reversed_at && <p className="bi-notice">Order reversed {stamp(receipt.reversed_at)}. This receipt records the original sale.</p>}
    <dl>
      <div><dt>Receipt / order</dt><dd className="wrap-id">{receipt.id}</dd></div>
      <div><dt>Posted</dt><dd>{stamp(receipt.posted_at)}</dd></div>
      <div><dt>Cashier</dt><dd>{receipt.cashier}</dd></div>
    </dl>
    <Table columns={["Item", "Qty", "Unit price", "Line total"]} empty="No order items."
      records={receipt.items.map(line => ({ id: line.product_id,
        cells: [<span className="stock-product"><strong>{line.name}</strong><small>{line.sku}</small></span>,
          line.quantity, money(line.price_minor), money(line.total_minor)] }))} />
    <dl className="receipt-totals">
      <div><dt>Total payable</dt><dd>{money(receipt.total_minor)}</dd></div>
      <div><dt>Payment</dt><dd>{payment ? paymentName[payment.method] + " · " + money(payment.amount_minor) : "Not recorded"}</dd></div>
      {payment?.tendered_minor != null && <div><dt>Cash tendered</dt><dd>{money(payment.tendered_minor)}</dd></div>}
      {payment?.change_minor != null && <div><dt>Change due</dt><dd>{money(payment.change_minor)}</dd></div>}
      {payment?.reference && <div><dt>Register reference</dt><dd>{payment.reference}</dd></div>}
    </dl>
    {payment && payment.method !== "cash" && <p>External payment recorded from cashier confirmation.</p>}
  </dialog>, document.body);
}
