# Proposal: Evidence-Gated Product Increment Candidates

## Why

The goal "what can we add more to this product" has no target user, problem statement or success metric. The workspace contains only governance files (`AGENTS.md`, `IDENTITY.md`, `.bob/`). The docling-pipelines source revision is not checked out, so current product behavior cannot be verified. Proposing a feature now would rest on unvalidated assumptions. The smallest safe increment is a documentation-only, evidence-gated candidate backlog. It lets the team pick features later on verified facts.

## What Changes

- Add one capability, `increment-candidates`. It is a candidate record format plus a selection rubric. It is documentation only.
- Candidate 1 (selected): a candidate backlog with a fixed record schema. Each record cites repository evidence, a target user, a problem and a measurable success metric.
- Candidate 2 (selected): a scoring rubric (value, risk, effort, scope fit) that picks the top 1-2 candidates. It is applied only to records that pass the evidence gate.
- No product code, public API, data schema, dependency or external system changes.

## Out of Scope (deferred, not included)

1. Implementing any product feature.
2. Choosing specific product features before the source revision is checked out and verified.
3. Changes to pipeline behavior, public interfaces or data schemas.
4. Cross-project integrations or new external dependencies.
5. External writes: merges, pushes, releases or comments outside approved Watchhouse flows.
6. Defining the target user and success metric for the product as a whole. This needs a human product decision.

## Impact

- Affected specs: new capability `increment-candidates` (ADDED only).
- Affected code: none.
- Compatibility: fully backward compatible. No breaking contract change, schema migration or cross-project coupling.

## Acceptance Criteria

1. A candidate record schema is documented with these required fields: id, title, target user, problem, evidence reference, success metric, risk, effort and scope-fit.
2. A candidate with no verifiable evidence reference is marked `unverified` and excluded from ranking.
3. The rubric ranks the verified candidates and selects at most 2.
4. Any candidate that changes scope, contracts, schemas or cross-project dependencies is marked `deferred` and is never selected.
5. The change adds no files outside `openspec/` and introduces no runtime dependency.
6. `openspec validate --strict` passes with zero requirement-length warnings.
