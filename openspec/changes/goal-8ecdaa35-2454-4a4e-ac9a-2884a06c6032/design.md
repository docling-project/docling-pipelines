# Design: Evidence-Gated Product Increment Candidates

## Context

The product's current behavior is unverified. The source revision is absent from the workspace, and the only project memory is an accepted planning decision with no feature content. Memory recall is untrusted evidence. The design therefore avoids claims about existing functionality.

## Goals

- Smallest deliverable increment: documentation only.
- Make every candidate traceable to evidence.
- Keep scope-changing ideas out of selection.

## Non-Goals

- Building features, tooling or automation.
- Fixing the product's target user or metric.

## Interfaces

The interface is a Markdown candidate record. Required fields:

| Field | Type | Rule |
|---|---|---|
| id | string | Unique within the backlog, e.g. `CAND-001` |
| title | string | Short, imperative |
| targetUser | string | Required; if unknown, status is `unverified` |
| problem | string | One sentence |
| evidence | list of strings | Paths or commit references in the verified repository |
| successMetric | string | Measurable |
| risk, effort | enum | `low`, `medium`, `high` |
| scopeFit | enum | `within`, `scope-changing` |
| status | enum | `unverified`, `verified`, `deferred`, `selected` |

Status rules:

- No evidence, no target user or no metric gives `unverified`.
- `scopeFit = scope-changing` gives `deferred`.
- Otherwise the record is `verified` and eligible for ranking.

## Selection Rubric

Score each `verified` candidate from 1 to 3 on value, with higher being better. Score risk and effort with `low` = 3, `medium` = 2 and `high` = 1. The total is the sum of the three scores. Ties go to the lower risk, then the lower effort. Select the top 1-2 candidates. If no candidate is `verified`, select none and record the reason.

## Decisions

- Documentation-only deliverable. This avoids API, schema and coupling risk.
- A hard evidence gate. This prevents the unvalidated-assumption problem found in the planning discussion.
- Deferral over inclusion for anything that alters scope or contracts.

## Risks and Trade-offs

- The backlog may be empty after the gate. That is an acceptable, honest result. Mitigation: a human supplies the target user and metric as a follow-up change.
- Scores are subjective. Mitigation: the rubric is fixed and tie-breaks are deterministic.

## Dependencies

None. A checked-out source revision is needed only to populate evidence in later candidates, not to deliver this increment.

## Migration

None.

## Open Questions

None blocking this increment. Target user and success metric are tracked as deferred item 6 in the proposal.
