# Stage U3 point of sale

## Checkpoint

U3 starts on `retailos-v2-next` at `8ef41c2`, clean and synchronized with origin after fetch. The POS will use store-scoped product availability, an advisory cart and an authoritative quote. Checkout will commit orders, historical prices and costs, stock movements, payment recording, audit events and publication markers in a single SQLite transaction.

Cash, cashier-confirmed UPI and cashier-confirmed card are the initial payment methods. The design keeps the current sales and revenue calculation and the whole-order reversal. Discounts, tax, split payments and partial returns are deferred.

## Slice status

- A implements the cashier catalog, exact SKU entry, category filters, guest or customer selection, editable cart and checked totals.
- B implements checkout and schema migration 9 for recorded payments. An order commits with its payment, stock movements, audit and publish marker. Checkout validates current stock and unit prices and replays the same sale for an identical retry.
- C implements persisted receipt preview, printing, scoped history and whole-order reversal.

## Cashier workflow

Open **Orders** and choose an authorized store. Search product names, filter categories, or enter an exact SKU and press Enter. The SKU field accepts keyboard-wedge input for existing SKU values. The catalog pages 24 results and shows current price, available quantity and low-stock warnings. Add items to the cart, edit quantities, and select a customer or leave the sale as a guest. Clearing the cart requires confirmation.

**Review checkout** requests a store-scoped stock and price check. The cart subtotal is advisory, and the review displays the authoritative payable amount. Checkout revalidates prices and stock before commit. A change in price requires a fresh review. Cash requires tender sufficient to cover the payable total. Change is the difference in integer paise. For UPI or card, the cashier confirms payment on their external terminal or app and may enter a short register reference. An external payment entry records the cashier's confirmation. The application does not call a provider or store card or banking details.

The renderer freezes an unconfirmed request and keeps the request ID, cart and payment in the current Electron session, scoped to the cashier and store. Retry reuses that request after a lost response. An open checkout is retained across sign-out and reauthentication in that renderer session. The pending retry state is session-local. The committed sale is durable across a full app restart. Held carts and inventory reservations are deferred.

## API, payment data and authority

- `GET /api/stores/{store_id}/pos/products` lists scoped operational availability and supports exact SKU lookup.
- `POST /api/stores/{store_id}/pos/quote` validates scoped items and computes a nonmutating quote.
- `POST /api/stores/{store_id}/pos/checkout` revalidates current stock and expected unit prices. Within one SQLite write transaction it reuses the order service, persists the payment, deducts stock through the existing ledger, and records order and payment audits and the order publication event. The renderer supplies quantities, expected unit prices and payment input. It does not supply the authoritative payable total.
- `GET /api/stores/{store_id}/pos/receipts/{order_id}` returns the original order lines and cashier/store details with payment and reversal status. It filters by authorized store and omits customer identity and unit cost.
- `GET /api/stores/{store_id}/orders` retains its existing list behavior and adds UTC date, customer and payment filters. Store scope applies ahead of aggregation or disclosure.

Schema 9 adds one `order_payments` row per paid order and a payment history index. Existing sales, imported orders and fixed demo orders remain visible with payment marked **Not recorded**. Checkout compares a canonical payload and cashier identity on retry. An identical request returns the same sale. Different use of the key returns a conflict. SQLite serializes writes and the existing movement service rejects negative stock. Primary schema-8 archives are validated against the original schema and upgraded in staging before restore. Current archives include the complete payment record, and the synthetic workspace backup boundary still applies.

## Receipts and reversals

The receipt preview is rendered from persisted order and payment facts. POS receipts snapshot store name, code and cashier display name at sale time. Earlier orders use the existing store and cashier records. A separate print stylesheet includes only the receipt, with a synthetic label in sandbox mode. Receipt details include historical unit price, line totals, tender and change where applicable. Historical unit cost appears in order details only for Owners and Store Managers.

Owners and assigned Store Managers can reverse an entire posted order. Staff can post sales and view scoped receipts, and Analysts have scoped read-only history and receipt access. A reversal restores the recorded quantities with compensating ledger movements and subtracts the original revenue and gross profit at publication. An identical reversal request replays the original result. A second reason conflicts. The original payment remains recorded, and a reversed receipt is visibly marked. Any external refund is handled separately.

## Verification commands

Run from `v2` using the existing development environment.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_pos.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
$env:RETAILOS_SMOKE_SCREENSHOTS = Join-Path (Get-Location).Path 'release-builds/u3-evidence'
npm.cmd run test:desktop -- --synthetic-only
$env:RETAILOS_SMOKE_SCREENSHOTS = ''
npm.cmd run test:desktop -- --retail-only
```

Before recovery, the focused suite passed four tests in 10.761 s after correcting a legacy backup fixture whose export destination collided with its source. It exercised quote accuracy, paise payment calculations, concurrent checkout, injected payment-record rollback, history and receipt privacy, idempotency, reversal reconciliation and schema-8 and schema-9 backup restore. The full V2 regression passed 38 tests in 106.204 s, including both externally recorded payment methods and retry after reauthentication. Backend code was unchanged during recovery, so these results were reused.

The interrupted desktop run exposed a mismatch between the reversal reason field and its submit handler. Recovery aligned those names and added restart assertions for the original cashier, historical prices, quantities, payment amount, tender and change. Recovery also made **Close receipt** dismiss the preview directly so reopening can mount a fresh dialog. The production TypeScript and Vite build passed after the fixes. The Windows retail suite covers sales, CSV import, role scope, analytics, AI, procurement and backup/restore.

The local evidence directory is `v2/release-builds/u3-evidence/`. The five existing views are `pos-product-selection`, `pos-cart`, `pos-checkout`, `pos-receipt` and `pos-history`. The preserved `pos-printable-receipt.pdf` is a 39,689-byte Electron PDF. To capture only the reversal view, set `RETAILOS_SMOKE_CAPTURE_ONLY=pos-reversal` along with the screenshot directory. Physical scanners and printers were outside test scope.

The final Windows run passed all seven launches under `npm.cmd run test:desktop`: three retail and four synthetic. All seven listeners closed. Staff completed a two-line cash sale and retried a deliberately lost response without a duplicate payment or stock deduction. After restarting, the Manager opened the original receipt, reversed the sale, reopened the receipt with its reversal status, and verified exact stock restoration. Publication restored the prior net revenue and gross profit. The return launch verified the original primary store, catalog, stock, accounts and empty order history. The three new `pos-reversal` captures complete 18 POS screenshots at 1024 × 768, 1366 × 768 and 1920 × 1080.

The local checkpoint uses `feat(pos): implement professional checkout and receipt workflows` on `retailos-v2-next`. Only the owner pushes after acceptance. Stage N, installer qualification and legacy audit tests are deferred.

## Changed files

- Backend under `v2/backend/`: `app.py`, `orders.py`, `pos.py`, `recovery.py`, `storage.py`
- UI under `v2/ui/src/`: `api.ts`, `main.tsx`, `pos-cart.tsx`, `pos-receipt.tsx`, `retail-shared.tsx`, `sales.tsx`, `workspace.css`
- Windows acceptance under `v2/desktop/`: `pos-smoke.cjs`, `smoke-window.cjs`, `synthetic-smoke.cjs`
- Tests and documentation: `v2/tests/test_pos.py`, `PROJECT_STATUS.md`, `V2_ARCHITECTURE.md`, `STAGE_U3.md`
