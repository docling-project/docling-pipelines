## ADDED Requirements

### Requirement: Downstream lazy-fetch ingest context propagation
During streaming flow preparation, `FlowBuilder` SHALL inject non-secret `ingest_source` facts and the unresolved `flow_definition` into downstream operator configurations (matching batch orchestration) so downstream operators such as `extract_operator` can lazily fetch external or Slack attachments.

#### Scenario: Downstream extract node receives ingest_source facts in streaming mode
- **WHEN** `FlowBuilder` prepares a compiled streaming graph whose root node is `ingest_source`
- **THEN** each node's runtime config includes non-secret `ingest_source` facts and `flow_definition` without exposing resolved secret values from `ingest_source`
