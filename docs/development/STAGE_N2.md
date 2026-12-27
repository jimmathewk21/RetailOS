# Stage N2 offline Store operations and synchronization

The network branch started at the published N1 commit `d6848fe`. Master owns versioned per-Store assignments and starting stock. Store installs its catalog, opening ledger and first outbox event in one transaction. Later catalog revisions preserve identifiers and history. Stores use the existing local POS and inventory services, with an outbox entry in the same transaction as each supported mutation. Master validates and applies a contiguous event sequence in SQLite before acknowledgment and publishes reconciled warehouse facts.

## Run and operate

Build in `v2` with `npm.cmd run build`. Use the Master and Store PowerShell configurations in the [Windows launch instructions](STAGE_N1.md#start-the-runtimes). Give each Store its own dedicated directory and provide the Master certificate and verified CA fingerprint as shown there.

On Master, register each Store, create the shared products, and open **Network → Store catalog**. Assign products, opening quantities and low-stock thresholds. Publish revision one and issue a one-time enrollment code. Enroll using the separate local Store owner. The worker installs the catalog automatically. Select **Sync now** for an immediate exchange. The Store enables **Orders** and **Inventory** after installation. Publish changes by updating Master products and publishing a new Store revision. Assigned SKUs remain stable. Deactivate a product and republish to stop new sales of that product.

Supported Store operations are paid guest checkout with cash or cashier-confirmed UPI/card, local printable receipts, whole-sale reversals, receipts and adjustments. Initial stock and thresholds come from the catalog. Customer profiles, shipments, unpaid order writes, transfers, and network backup or restore remain gated. Schema 11 adds `sync_catalogs`, `sync_state`, `sync_outbox`, `sync_inbox` and `sync_device_progress`. [Network contracts and retry behavior](NETWORK_ARCHITECTURE.md#offline-synchronization)

For a connectivity failure, restore access to the same trusted Master and allow the worker to retry. For a blocked event, keep the original Store directory and its Windows account available, record the event ID and error, and escalate for reconciliation. Avoid deleting outbox records or cloning a workspace. Offline revocation cannot stop local transactions. It denies the next authenticated Master request. Device replacement, key rotation and recovery across Windows accounts are deferred.

## Acceptance

Run in `v2` with Windows Python and OpenSSL on PATH.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sync.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_network.py
npm.cmd run build
git diff --check
```

- **1 integrated synchronization test passed in 13.314 s** on one Windows machine with one Master, two Store processes and genuine loopback TLS. The fixture observed 670.6 ms for both catalog bootstraps and ACKs, including enrollment. Restart and replay through acknowledgment for both Stores took 1157.9 ms, including the restarted Store's process startup. These are individual fixture timings.
- The fixture verified different catalogs, idempotent openings, offline checkout, durable payments and stock changes, restart with three queued events, committed-prefix recovery, ignored first ACK body and replay, duplicate/conflicting IDs, missing sequence, unsupported version, invalid totals, scope checks, revocation, and rollback when the outbox insert fails. Gross revenue and profit reconciled to 3,150 and 1,600 paise across the Stores and to 700 and 500 paise after reversing Store A's sale. Payments retained their original amounts, and Store and Master stock totals matched.
- **3 N1 regression tests passed in 18.282 s**, covering Windows DPAPI, TLS and tenant isolation, and legacy Standalone recovery. TypeScript/Vite production build and whitespace checks passed. Initial fixture runs surfaced outdated pre-bootstrap route expectations and a connection closed before the server finished reading the lost-ACK request. The final fixture discards the ACK body after receiving HTTP headers and tests a replay from the still-pending Store.
- Full backend regression, Electron and representative screenshots follow at the N3 gate. Physical multi-computer LAN and the installer have no qualification in this checkpoint.

## Changed files

- Backend under `v2/backend/`: `accounts.py`, `app.py`, `catalog.py`, `inventory.py`, `network_admin.py`, `network_api.py`, `network_client.py`, `orders.py`, `pos.py`, `recovery.py`, `storage.py`, `sync_contract.py`, `sync_master.py`, `sync_schema.py`, `sync_store.py`.
- Renderer under `v2/ui/src/`: `api.ts`, `main.tsx`, `network.tsx`, `stock.tsx`.
- Verification: `v2/tests/test_network.py`, `v2/tests/test_sync.py`, `v2/desktop/smoke-window.cjs`.
- Documentation: `STAGE_N2.md`, `NETWORK_ARCHITECTURE.md`, `PROJECT_STATUS.md`, `V2_ARCHITECTURE.md`.
