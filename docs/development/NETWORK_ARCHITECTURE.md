# RetailOS Master–Store architecture

## Runtime and data ownership

Standalone remains the default. It keeps local retail, POS, analytics, backup/restore and synthetic workspaces. Master owns the organization, Store registry, enrollment, shared product definitions, per-Store catalog assignments, and consolidated reporting. Each Store owns its assigned local users, sales, payments, stock movements, and reversals. An enrolled Store can transact after it installs its first catalog. Master retail writes and distributed transfers are disabled.

Every process owns local SQLite and DuckDB files, with an exclusive workspace lock. Master and Store require dedicated directories and durable runtime bindings. Startup rejects a database bound to another mode or directory and rejects adopting an existing unbound workspace as a network runtime. Store device keys are held outside the database. Network-mode backup/restore and runtime copying remain outside this checkpoint. Standalone imports supported schema-8, schema-9 and schema-10 archives. Use separate disposable Master and Store roots for network tests. U2B synthetic workspaces remain outside networking.

## Identities and enrollment

In RC2 a new Master requires a locally provisioned owner setup code. A fresh Store uses a Master-issued code, verified TLS settings and locally chosen credentials. Existing accounts keep their sign-in flow. [RC2 setup](STAGE_P.md#preview-installation-and-owner-setup)

The Master allocates an organization UUID and runtime UUID. It uses existing store UUIDs as organization-scoped store identifiers. Each Store has its own runtime UUID and distinct locally enrolled user IDs. Master associates a device UUID with an organization, store and Store runtime at redemption. Master registers eligible active stores through its local owner interface. Only the owner can issue, cancel or revoke credentials.

Enrollment codes have 256 random bits and expire after 10 minutes. Issuing a replacement cancels any prior unused code for that store. The Master stores token digests and redeems once under a SQLite write transaction. One store and one runtime can each bind one device in N1. Revocation denies the next authenticated call. Replacement and key rotation are intentional future workflows pending safe treatment of unsynchronized transactions. Revocation cannot erase or control a disconnected Store database.

Store generates its own independent random device token, saves it with per-user Windows DPAPI, and submits it during trusted TLS enrollment. It keeps a pending key long enough to attempt an authenticated status request after a lost response. The verifier and association commit with the Master redemption. The renderer can submit an enrollment code and read scoped status. Permanent device credentials stay in the backend and outside logs and backup files. Treat the operating-system account running RetailOS as trusted. [Windows DPAPI](https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)

## Transport and exposure

Master networking requires an explicit loopback or private IPv4 bind address, port, TLS certificate chain and private key. The listener uses a separate, versioned application and has no desktop routes. Standalone and Store retain their loopback desktop APIs and normal user authentication. Store connects to an explicitly configured HTTPS origin using an out-of-band verified private CA bundle with a mandatory SHA-256 file fingerprint. TLS verifies the cert chain and hostname, requires TLS 1.2 or newer, and uses no HTTP fallback, proxies, or redirects. Use a dedicated private CA and verify its fingerprint through a trusted channel. Firewalls and the CA/key lifecycle remain under operator control. [Python TLS client configuration](https://docs.python.org/3/library/ssl.html#ssl.PROTOCOL_TLS_CLIENT)

The threat model includes unauthorized LAN devices, intercepted traffic, token replay, scope escalation, and accidental socket exposure. It excludes a compromised operator account, unlocked process memory, stolen CA keys and denial of service by a network flood. A bounded enrollment request and a shared rate limit reduce application-level load. Reverse proxies, public interfaces, and LAN firewall changes are outside this checkpoint.

## Network interfaces

| Listener | Route | Authority and response |
|---|---|---|
| Master TLS | `GET /network/v1/protocol` | Protocol version |
| Master TLS | `POST /network/v1/enroll` | One enrollment code and the Store runtime's new device key. The Master chooses the organization and store. |
| Master TLS | `POST /network/v1/heartbeat` | Device bearer token. Returns the assigned identity and records authenticated contact. |
| Master TLS | `GET /network/v1/organizations/{organization}/stores/{store}` | Device bearer token plus an exact scope match. Returns the assigned configuration. |
| Master TLS | `GET /network/v1/catalog/{after}` | Device bearer token. Returns the next immutable revision for the assigned Store, if published. |
| Master TLS | `POST /network/v1/events` | Device bearer token. Accepts an ordered batch and acknowledges the committed prefix. |
| Master desktop loopback | `/api/network` | Owner session and desktop launch credential. Lists status, issues codes, cancels unused codes and revokes devices. |
| Master desktop loopback | `/api/network/stores/{store}/catalog` | Owner session and desktop launch credential. Reads the latest revision and publishes a new one. |
| Store desktop loopback | `/api/network` | Local owner session and desktop launch credential for enrollment, status, connectivity check and manual sync. |

The Master allows 30 enrollment attempts per minute across the listener and accepts at most 2,048 bytes per enrollment body. Validated business event requests allow at most eight events and 192 KiB per body. Request errors avoid echoing inputs. The Store creates its local account explicitly before enrollment. A successful enrollment inserts the Master-assigned store UUID locally, with name, code, city and region. Other local users require explicit Store assignment. The identity and installed catalog remain available offline.

A Store retains its DPAPI-protected pending key after interrupted enrollment so a new status check can recover a committed assignment. The vault binds the token to the configured HTTPS origin, CA fingerprint and Store runtime ID. A lost Windows credential store can make enrollment unrecoverable. Keep secrets under the original Windows user and use the future device replacement workflow when moving hardware or changing keys. Network runtimes cannot import Standalone backups or export a credential-bearing runtime backup through the app.

## Offline synchronization

The event envelope carries `protocol_version`, `schema_version`, `event_id`, `organization_id`, `store_id`, `device_id`, monotonically increasing `device_sequence`, `event_type`, `transaction_id`, UTC `occurred_at`, `catalog_revision`, the versioned `payload`, and its `payload_sha256` digest. The digest covers compact JSON encoded in ASCII with sorted keys and escaped Unicode. Event and transaction identifiers are lowercase UUIDs without separators. Money uses integer paise. Sales retain original line price and cost. Stock uses quantity deltas. Reversals reference the original order. The authenticated device scope must match every envelope.

Store commits its outbox event with the underlying business transaction. Master uses a savepoint per event and commits accepted facts and deduplication records before returning the accepted prefix. An exact duplicate acknowledges prior acceptance. A conflicting ID, unsupported version, invalid event or sequence gap blocks delivery at that event. Store retains the original immutable envelope and retries the unacknowledged prefix. The worker checks every two seconds and retries failures with backoff capped at 60 seconds. The TLS client uses a four-second socket timeout.

The first catalog revision installs authorized products, low-stock thresholds and audited opening stock together with a `catalog.applied` event. Subsequent revisions preserve assigned SKU identities and stock balances. Catalog installation participates in device sequence order, so sales queued before a price or cost change still validate against the earlier revision. Master reconstructs stock from opening and movement events. Warehouse refresh uses the existing single-writer publication and retains the last reconciled snapshot on failure.

## Operations and analytics

Master Network uses the last authenticated device contact to describe connectivity and shows the last successful synchronization and last pending count reported separately. Store drill-down reads accepted payments and stock from Master SQLite. Reports use the independent DuckDB publication, with date and Store filters and publication freshness in exported CSV metadata. The inventory projection takes per-Store active status from the latest accepted catalog at publication. Customer identity and shipment facts are unavailable in network reporting. [Stage N3 operation and verification](STAGE_N3.md)

Master predictive models use the reconciled warehouse and assigned Store scope. Master decision intelligence additionally checks the reported delivery state and the applied catalog revision. Review tasks stay in Master's internal workflow. [Stage M](STAGE_M.md), [Stage D](STAGE_D.md)

Master owns notification consent, recipient scope and delivery across its Stores. Store devices have no access to notification routes or provider configuration. [WhatsApp policy](STAGE_W.md) [Preview profiles and LAN checklist](STAGE_R.md)
