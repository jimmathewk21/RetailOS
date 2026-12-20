# RetailOS 2.0 project status

RetailOS 2.0 will combine retail operations and analytics with evaluated AI recommendations in an installable Windows and macOS application. The development branch is `retailos-v2`. The annotated `retailos-v2-baseline` tag preserves the original prototype at `18c919f1eaa9525678d90260af0f70e568f66400`.

| Stage | Status | Deliverable |
|---|---|---|
| 0D | Accepted | [Static repository audit](STAGE_0D_STATIC_AUDIT.md) |
| 0E.1 | Accepted | [Isolated environment and dependency results](STAGE_0E1_ENVIRONMENT_VERIFICATION.md) |
| 0E.2 | Audit complete, pending owner acceptance | [Data pipeline and warehouse runtime verification](STAGE_0E2_DATA_PIPELINE_WAREHOUSE_VERIFICATION.md) |
| 0E.3 | Proposed | Verify KPI and API outcomes on a fresh copy of the reconciled synthetic fixture |
| Later 0E checkpoints | Pending | API and service verification, KPI reconciliation, model behavior and resource measurements |
| Modernization | Pending | Define operational workflows and data ownership, evaluate architecture options, then implement and package in accepted substages |

## Critical blockers

- The historical warehouse, batch scheduler and simulated order stream have separate data paths. Establish a single source for operational transactions and agree how those transactions update analytical facts.
- Several processes open the same DuckDB file directly. Stage 0E.2 confirmed that a late rebuild failure erases previously loaded shipments. The combined builder also fails at shipment registration with the resolved DuckDB 2.0.1 connection.
- Default demo credentials, browser-exposed keys and incomplete store isolation prevent use with real business data.
- The decision feed labels recommendations as executed without a corresponding order, transfer or stock movement.
- With pandas 3.1.2, the CSV cleaner fails on the date comparison. The audit also confirmed null customer surrogate keys, duplicate current versions with overlapping snapshots, store-key reassignment, and double-counted sales after partition replay. Seven basic metrics reconciled on the synthetic warehouse. Full KPI and API verification remain open.
- The current models learn formulas from their input features and have no held-out evaluation.
- Dependency resolution, fresh setup and frontend checks are tracked in the 0E.1 report. The desktop stack remains undecided.

## Git policy

Preserve baseline history, attribution and tag. Agents create granular, meaningful Conventional Commits when the task authorizes them. Only the repository owner pushes, once per accepted development substage. Internal checkpoints need no separate push. See [AGENTS.md](../../AGENTS.md).
