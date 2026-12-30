# Design

## Decision

Use the existing `mandatory` tag in `ACLOperator.get_metadata()`, as `ChunkerOperator` does. The Output tab and
the shared feature propagator already consume that tag, so neither needs a change.

## Trade-off

Enrichment uses the same drop rule as validation and execution; it does not repair invalid saved flows.
