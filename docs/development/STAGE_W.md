# Stage W WhatsApp notifications

Standalone and Master have a **WhatsApp** workspace. Store runtimes and synthetic sandboxes have no notification service or endpoints. Simulation is the default, automatic alerts start disabled, and owner test simulation never contacts the provider. Managers can see their own history for currently assigned Stores. Only owners configure routing, verify recipients, view organization-wide history and authorize a live provider.

Recipients sign in with their own RetailOS account, enter a country-code phone number, choose preferences and explicitly opt in. The owner checks possession and identity in person or by independently sourced callback, then records verification against the masked number's current revision. Owner routing selects specific Stores, alert categories and severity thresholds. Both sets of preferences must permit an alert. A number change clears verification. Opt-out cancels queued alerts. Delivery rechecks current roles, Store assignment, verification, consent and policy. An emergency stop cancels queued requests and disables further dispatch. A request already sent to the provider can finish.

The worker evaluates qualified decision evidence and live Master sync incidents, deduplicates recipients and events, and enforces per-Store/category cooldown and per-recipient daily limits. Covered events include critical stock, stockout prediction, replenishment approval, excess, revenue anomaly, blocked or stale Store synchronization and failed decision execution. Stale, synthetic and unqualified evidence is suppressed. Notifications carry a category and Store code. Transaction values, credentials, contact lists and evidence details stay in RetailOS.

Schema 13 adds the policy, protected phone registry, outbox and delivery history. Queued records survive restart. In-flight records whose result was lost become **delivery unknown**. The worker retries documented HTTP 429 responses with bounded backoff and a three-attempt budget. A definitive 4xx rejection fails safely. Timeouts, unrecognized responses and 5xx outcomes may have been accepted, so workers do not resend them. With a Message SID, an owner can use **Check provider status** to make an authenticated status lookup. Provider acceptance and confirmed delivery remain distinct. With no SID, review the matching Twilio console logs before arranging any follow-up delivery. There is no public webhook. Standalone restore preserves history, stops dispatch, cancels queued records and requires renewed verification and consent before reuse. Network restore remains disabled.

## Configure the sender

Register an organization-owned WhatsApp sender in Twilio and a WhatsApp-approved template. RetailOS sends the template SID with two placeholders, the category and Store code. An example template is “RetailOS has a {{1}} alert for Store {{2}}. Sign in to RetailOS to review.” Approval is determined by Meta. The adapter uses a Twilio API key and secret over HTTPS. It always uses templates, including inside the 24-hour customer service window. Sandbox enrollment requires the test recipient to join the Sandbox, whose pre-approved templates and sender restrictions differ from an organization sender.

From `v2`, under the Windows account that runs RetailOS, run:

```powershell
.\.venv\Scripts\python.exe -m backend.notification_provider 'C:\path\to\initialized-workspace'
```

The command prompts for the Account SID, API key SID, API key secret, registered sender and template SID. It writes a Windows DPAPI-protected file in that workspace. For an installed app, run the bundled Python from `resources\runtime` with the same module and workspace argument. Set `$env:RETAILOS_WHATSAPP_LIVE = '1'` in the dedicated launch shell and restart the app. Then the local owner must select Twilio and expressly authorize live delivery when saving the policy. Keep that environment variable unset for simulation or shared shells. Do not copy the DPAPI file between Windows accounts or workspaces.

Official requirements were checked before implementation. [WhatsApp Business Messaging Policy](https://business.whatsapp.com/policy), [Twilio API authentication](https://www.twilio.com/docs/usage/requests-to-twilio), [sender registration](https://www.twilio.com/docs/whatsapp/self-sign-up), [approved templates](https://www.twilio.com/docs/whatsapp/tutorial/send-whatsapp-notification-messages-templates), [conversation window](https://www.twilio.com/docs/api/errors/63016), [delivery states](https://www.twilio.com/docs/messaging/api/message-resource), [safe rate-limit retries](https://www.twilio.com/docs/api/errors/20429), [Sandbox limitations](https://www.twilio.com/docs/whatsapp/sandbox).

## Acceptance

From `v2`, run `.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_notifications.py -v`, the same command with `test_sync.py`, `npm.cmd run build`, and `npm.cmd run test:desktop -- --network-only`.

Five notification tests passed in 10.691 s. They exercised simulated delivery, the mock-only Twilio adapter, recipient normalization and exact-number verification, Store authorization, disabled and opted-out recipients, cooldown, daily limits, stale evidence, deduplication, queued restart, ambiguous outcomes, safe retries, concurrency, and emergency stop. Two TLS tests passed in 16.791 s and confirmed device isolation. The production build and four network Electron launches passed, including the Master simulation action. Initial fixture runs revealed that cooldown needed to cover failed and suppressed records. An earlier Electron attempt timed out before enrollment. The final run passed.

Live Twilio or WhatsApp delivery was neither authorized nor tested. Synthetic API isolation is part of the final regression. The W implementation adds the backend provider, policy, events and dispatch modules, the WhatsApp renderer, schema migration, restore reset, and tests under `v2`.

The W checkpoint message is `feat(notifications): add scoped WhatsApp notification workflows and durable delivery`. The separate Preview packaging, installed-test harness and release recovery regression belong to R.
