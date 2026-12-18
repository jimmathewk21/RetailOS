# RetailOS 2.0 project status

RetailOS 2.0 will combine retail operations and analytics with evaluated AI recommendations in an installable Windows and macOS application. The development branch is `retailos-v2`. The annotated `retailos-v2-baseline` tag preserves the original prototype at `18c919f1eaa9525678d90260af0f70e568f66400`.

| Stage | Status | Deliverable |
|---|---|---|
| 0D | Accepted | [Static repository audit](STAGE_0D_STATIC_AUDIT.md) |
| 0E.1 | Verification documented, pending owner acceptance | [Isolated environment and dependency results](STAGE_0E1_ENVIRONMENT_VERIFICATION.md) |
| 0E.2 | Proposed | Small synthetic fixture and controlled verification of bootstrap, cleaning and warehouse loading |
| Later 0E checkpoints | Pending | API and service verification, KPI reconciliation, model behavior and resource measurements |
| Modernization | Pending | Define operational workflows and data ownership, evaluate architecture options, then implement and package in accepted substages |

## Critical blockers

- The historical warehouse, batch scheduler and simulated order stream have separate data paths. Establish a single source for operational transactions and agree how those transactions update analytical facts.
- Several processes open the same DuckDB file directly. The manual rebuild drops tables without a whole-build transaction or tested recovery.
- Default demo credentials, browser-exposed keys and incomplete store isolation prevent use with real business data.
- The decision feed labels recommendations as executed without a corresponding order, transfer or stock movement.
- Ingestion validation, customer history and KPI correctness need runtime reconciliation. The current models learn formulas from their input features and have no held-out evaluation.
- Dependency resolution, fresh setup and frontend checks are tracked in the 0E.1 report. The desktop stack remains undecided.

## Git policy

Preserve baseline history, attribution and tag. Agents create granular, meaningful Conventional Commits when the task authorizes them. Only the repository owner pushes, once per accepted development substage. Internal checkpoints need no separate push. See [AGENTS.md](../../AGENTS.md).
