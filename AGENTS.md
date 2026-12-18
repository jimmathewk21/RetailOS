# RetailOS development instructions

## Repository discipline

- Continue development on `retailos-v2`. Preserve the original repository history, attribution, and the `retailos-v2-baseline` tag.
- Never force-push or rewrite existing history without explicit authorization. Agents must never push to GitHub. Only the repository owner may push.
- The owner pushes once per accepted development substage, such as Stage 1A or 1B. Internal implementation checkpoints do not require individual pushes.
- Create local commits only when the current task explicitly authorizes them. Use granular, independently meaningful Conventional Commits. Avoid empty commits and artificial splits intended to increase contribution counts.
- Avoid squash merges when preserving meaningful commit history is required.

## Engineering discipline

- Stay within the authorized stage and report unrelated defects without silently fixing them.
- Keep tests and evidence reproducible. Distinguish verified results from assumptions. Never fabricate performance, security, or ML metrics.
- Use synthetic data for development and verification. Keep credentials and personal data out of reports and commits. Send real external notifications only with explicit authorization.
- Report significant blockers, failures, and limitations.
- Preserve persistent data. Obtain explicit authorization before destructive operations. Prefer safe, reversible changes that can be verified independently.

## Completion reporting

Every stage completion report must include the implemented changes, files created or modified, commands executed, tests and results, failures and unresolved blockers, decisions made without explicit owner guidance, local commits created, final Git status, push status, and the recommended next checkpoint.
