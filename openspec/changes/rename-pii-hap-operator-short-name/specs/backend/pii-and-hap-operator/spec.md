## ADDED Requirements

### Requirement: Operator short name
The operator SHALL be registered and selected in flow JSON under the short name `pii_and_hap_extract_redact`. The previous short name `pii_and_hap` SHALL NOT resolve to any operator, and no alias, fallback or deprecation shim SHALL exist for it. Operator metadata and the operator palette SHALL list the operator only under `pii_and_hap_extract_redact`. Operator parameters, output columns, metadata keys and provider behavior SHALL be unchanged by the name.

#### Scenario: Flow uses the new short name
- **WHEN** a flow node has `"type": "pii_and_hap_extract_redact"` and valid operator configuration
- **THEN** flow validation resolves the node to the PII and HAP operator and the flow executes

#### Scenario: Flow uses the old short name
- **WHEN** a flow node has `"type": "pii_and_hap"`
- **THEN** flow validation fails with an error that operator `pii_and_hap` is not available, `FlowValidationException` is raised, and no operator runs

#### Scenario: Operator metadata lists only the new name
- **WHEN** a client requests operator metadata through `GET /api/v1/operators/metadata` or `docling-pipelines --list-operators`
- **THEN** the PII and HAP operator appears with `short_name` `pii_and_hap_extract_redact` and no entry with `short_name` `pii_and_hap` is returned

## MODIFIED Requirements

### Requirement: HAP-only huggingface provider selection
The operator SHALL accept `huggingface` as `hap_provider`. It SHALL reject `huggingface` as `pii_provider`, and as the legacy `provider` when PII is in `expected_redactions`, with an error that says the provider does not support PII detection and lists the providers that do. This error SHALL be reported by flow validation and SHALL stop execution before any document is processed.

#### Scenario: Local PII and HAP pipeline
- **WHEN** a flow configures `pii_and_hap_extract_redact` with `pii_provider: "presidio"`, `hap_provider: "huggingface"` and `expected_redactions: ["pii", "hap"]`
- **THEN** flow validation succeeds and PII is detected by `presidio` and HAP by `huggingface`

#### Scenario: Selected as PII provider
- **WHEN** a flow sets `pii_provider: "huggingface"` with PII in `expected_redactions`
- **THEN** flow validation fails with an error naming `huggingface`, stating that it does not support PII detection, and listing the PII-capable providers

#### Scenario: Legacy provider key with HAP only
- **WHEN** a flow sets `provider: "huggingface"` and `expected_redactions: ["hap"]`
- **THEN** HAP detection uses `huggingface` and no PII provider is required

### Requirement: Per-process model sharing
Within one process the provider SHALL load each `(model_id, revision, device)` at most once and share it across operator instances, batches and threads. Concurrent detection on a shared model SHALL return the same results as sequential detection. This guarantee applies within a single process: when batches are distributed across separate worker processes (e.g. via the Prefect work-pool strategy), each worker process loads the model independently, once per that process.

#### Scenario: Concurrent micro-batches
- **WHEN** a flow with micro-batching runs several `pii_and_hap_extract_redact` batches concurrently with the same `huggingface` config using the default thread-pool strategy
- **THEN** the model is loaded once in that process and every batch returns the same detections it would return if run alone

#### Scenario: Different revisions
- **WHEN** two nodes in one process use the same `model_id` with different `revision` values
- **THEN** each revision is loaded once and used only by its own node

### Requirement: Startup validation uses detection validation
At operator startup, each PII or HAP provider SHALL be validated through its detection validation, and the validation result SHALL report the `detection` context and list configuration errors on failure. This SHALL hold for providers backed by an adapter that also supports inference or embeddings, including `watsonx`.

#### Scenario: WatsonX validation reports the detection context
- **WHEN** a flow configures `pii_and_hap_extract_redact` with a `watsonx` provider and the operator validates it at startup
- **THEN** the validation result has `context` set to `detection`

#### Scenario: WatsonX configuration error
- **WHEN** the `watsonx` provider configuration has no `api_key`
- **THEN** validation fails with an error naming the missing `api_key`
