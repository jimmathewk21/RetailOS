# RetailOS Master–Store architecture

## Runtime and data ownership

Standalone remains the default. It keeps local retail, POS, analytics, backup/restore and synthetic workspaces. Master owns an organization, its store registry, enrollment and device status. Store owns its separate local database, local users, and one assigned store identity. N1 provisions identity and connectivity. Store business writes and Master retail writes are gated while catalog, opening balances, and operational synchronization await N2. Automatic decisions and synthetic workspace operations are available only under their existing Standalone rules.

Every process owns local SQLite and DuckDB files, with an exclusive workspace lock. Master and Store require dedicated directories and durable runtime bindings. Startup rejects a database bound to another mode or directory and rejects adopting an existing unbound workspace as a network runtime. Store device keys are held outside the database. Network-mode backup/restore and runtime copying are outside N1. Standalone retains schema-8 and schema-9 backup import. Use separate disposable Master and Store roots for network tests. U2B synthetic workspaces remain outside networking.

## Identities and enrollment

The Master allocates an organization UUID and runtime UUID. It uses existing store UUIDs as organization-scoped store identifiers. Each Store has its own runtime UUID and distinct locally enrolled user IDs. Master associates a device UUID with an organization, store and Store runtime at redemption. Master registers eligible active stores through its local owner interface. Only the owner can issue, cancel or revoke credentials.

Enrollment codes have 256 random bits and expire after 10 minutes. Issuing a replacement cancels any prior unused code for that store. The Master stores token digests and redeems once under a SQLite write transaction. One store and one runtime can each bind one device in N1. Revocation denies the next authenticated call. Replacement and key rotation are intentional future workflows pending safe treatment of unsynchronized transactions. Revocation cannot erase or control a disconnected Store database.

Store generates its own independent random device token, saves it with per-user Windows DPAPI, and submits it during trusted TLS enrollment. It keeps a pending key long enough to attempt an authenticated status request after a lost response. The verifier and association commit with the Master redemption. The renderer can submit an enrollment code and read scoped status. Permanent device credentials stay in the backend and outside logs and backup files. Treat the operating-system account running RetailOS as trusted. [Windows DPAPI](https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)

## Transport and exposure

Master networking requires an explicit loopback or private IPv4 bind address, port, TLS certificate chain and private key. The listener uses a separate, versioned application and has no desktop routes. Standalone and Store retain their loopback desktop APIs and normal user authentication. Store connects to an explicitly configured HTTPS origin using an out-of-band verified private CA bundle with a mandatory SHA-256 file fingerprint. TLS verifies the cert chain and hostname, requires TLS 1.2 or newer, and uses no HTTP fallback, proxies, or redirects. Use a dedicated private CA and verify its fingerprint through a trusted channel. Firewalls and the CA/key lifecycle remain under operator control. [Python TLS client configuration](https://docs.python.org/3/library/ssl.html#ssl.PROTOCOL_TLS_CLIENT)

The threat model includes unauthorized LAN devices, intercepted traffic, token replay, scope escalation, and accidental socket exposure. It excludes a compromised operator account, unlocked process memory, stolen CA keys and denial of service by a network flood. A bounded enrollment request and a shared rate limit reduce application-level load. Reverse proxies, public interfaces, and LAN firewall changes are outside this checkpoint.

## N1 interfaces and bootstrap

| Listener | Route | Authority and response |
|---|---|---|
| Master TLS | `GET /network/v1/protocol` | Protocol version |
| Master TLS | `POST /network/v1/enroll` | One enrollment code and the Store runtime's new device key. The Master chooses the organization and store. |
| Master TLS | `POST /network/v1/heartbeat` | Device bearer token. Returns the assigned identity and records authenticated contact. |
| Master TLS | `GET /network/v1/organizations/{organization}/stores/{store}` | Device bearer token plus an exact scope match. Returns the assigned configuration. |
| Master desktop loopback | `/api/network` | Owner session and desktop launch credential. Lists status, issues codes, cancels unused codes and revokes devices. |
| Store desktop loopback | `/api/network` | Local Owner session and desktop launch credential. Displays assignment and trust, enrolls and checks connectivity. |

The Master allows 30 enrollment attempts per minute across the listener and accepts at most 2,048 bytes per enrollment body. Request validation uses generic errors without echoing input. The Store's local account is created explicitly before enrollment and does not share a Master password. A successful enrollment inserts the real Master-assigned store UUID locally, with name, code, city and region. Other local users require an explicit assignment to that Store. The assigned identity remains available offline after enrollment. Verifying current contact requires TLS connectivity. Catalog deployment, opening stock, offline checkout and a controlled replacement workflow are N2 or later.

A Store retains its DPAPI-protected pending key after interrupted enrollment so a new status check can recover a committed assignment. The vault binds the token to the configured HTTPS origin, CA fingerprint and Store runtime ID. A lost Windows credential store can make enrollment unrecoverable. Keep secrets under the original Windows user and use the future device replacement workflow when moving hardware or changing keys. Network runtimes cannot import Standalone backups or export a credential-bearing runtime backup through the app.

## N2 contract design

The future event envelope carries `protocol_version`, `schema_version`, `event_id`, `organization_id`, `store_id`, `device_id`, monotonically increasing `device_sequence`, `event_type`, `transaction_id`, UTC `occurred_at`, `catalog_revision`, the versioned `payload`, and a `payload_sha256` digest over the canonical payload encoding defined for that schema version. Use UUID event and transaction identifiers. Keep monetary amounts in integer paise, explicit quantity deltas, original line price/cost, and reversal references. The authenticated device scope must equal the envelope scope. Validate the schema, digest and immutable payload associated with each event ID before acceptance. Device authentication and TLS establish source attribution.

Commit a local sale or reversal and its outbox event in the same SQLite transaction. Master commits the accepted movement/facts and deduplication record atomically before acknowledging `event_id`, the accepted sequence, and the highest contiguous sequence. Retry the identical envelope after timeout or lost acknowledgment. An exact duplicate returns the prior acceptance without reapplying. An ID reused with different content is a conflict. Report unsupported versions and sequence gaps explicitly. The Store retains unacknowledged records for retry or operator review.

Master publishes versioned catalog revisions. N2 bootstrap must install the authorized catalog revision and audited opening stock on the assigned Store before enabling checkout. Persist bootstrap progress and the applied revision atomically with the installed records. Store events preserve the observed price and catalog revision; discrepancies are recorded for reconciliation. Receipt, sale and reversal movements reconcile with the originating store ledger instead of overwriting inventory. Hold dependent out-of-order events until the gap is resolved. Preserve transactional history and audit adjustments during conflict resolution. Distributed transfers remain gated until reservation, dispatch and receipt have defined ownership. N1 carries identity and configuration only.
