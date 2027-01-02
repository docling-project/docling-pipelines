# Spec Delta

## MODIFIED Requirements

### Requirement: Flow validated before operator execution
After the cancellation check, `FlowExecutor.execute()` SHALL validate the flow definition via `FlowValidator`. If validation produces errors, a `FlowValidationException` SHALL be raised and execution SHALL be aborted. If validation produces only warnings (no errors), execution SHALL proceed with the warnings logged. `disable_validation` in `global_config` or the flow run params SHALL bypass the DAG structural validation only; it SHALL NOT bypass built-in parameter validation.

#### Scenario: Validation errors abort execution
- **WHEN** `execute()` is called with a flow definition containing an unknown operator
- **THEN** a `FlowValidationException` is raised with non-empty `errors` before any operator runs

#### Scenario: Validation warnings do not abort execution
- **WHEN** `execute()` is called with a flow that produces only warnings (e.g. non-critical connectivity issues)
- **THEN** the warnings are logged and execution proceeds normally

#### Scenario: Validation disabled via global_config
- **WHEN** `execute()` is called with `global_config.disable_validation = true`
- **THEN** DAG structural validation is skipped, built-in parameter validation still applies, and the flow proceeds to execution when its parameters are valid

## ADDED Requirements

### Requirement: Parameter preflight precedes runtime resource initialization
After the existing cancellation check, execution SHALL validate the final merged effective built-in operator parameters before initializing operator resources, using the same rules as Python, JSON, CLI, and REST static validation. Failures SHALL identify the node and field and abort the run. Enforcement SHALL be unconditional: no warning-only mode, no toggle, and `disable_validation` SHALL NOT bypass it.

#### Scenario: Invalid value before vector connection
- **WHEN** a flow contains an invalid built-in parameter and its vector database is unavailable
- **THEN** execution reports the parameter error before connecting to that database or running an operator

#### Scenario: Already cancelled
- **WHEN** the job run is already cancelling before execution
- **THEN** existing cancellation handling aborts execution before parameter preflight

#### Scenario: Graph validation disabled
- **WHEN** a flow disables graph validation and supplies an invalid built-in parameter
- **THEN** parameter preflight still rejects that parameter while the configured graph-validation bypass remains effective

#### Scenario: Saved flow with a previously ignored field
- **WHEN** a flow saved earlier contains an unknown authored key and is executed
- **THEN** execution fails with the node and field named instead of ignoring the key or only logging a warning

#### Scenario: Invalid job override with graph validation disabled
- **WHEN** a saved flow sets `chunk_size=512` on a chunker node and disables graph validation, and a job run supplies a node-scoped override (`params[<node name>] = {"chunk_size": "large"}`)
- **THEN** parameter preflight validates the final merged settings and rejects the invalid override before initializing operator resources

#### Scenario: Existing runtime precedence preserved
- **WHEN** settings are merged for preflight
- **THEN** precedence is `global_config` < top-level job-run `configuration` < saved node `config` < node-scoped job-run entries, matching `create_executor()`

#### Scenario: Top-level override masked by saved node configuration
- **WHEN** a job run supplies a top-level `chunk_size` override and the saved chunker node explicitly sets `chunk_size`
- **THEN** the saved node value is the effective setting, consistent with the existing runtime merge, and preflight validates that effective value

#### Scenario: Stringified REST job-run override
- **WHEN** `POST /api/v1/job_runs` supplies `configuration` `{"batch_size": "100"}` (values are strings per `JobRunConfigurationModel`) and `batch_size` is an integer field
- **THEN** preflight decodes the canonical string at the job-run boundary and accepts it, while a non-decoding value such as `{"batch_size": "large"}` is rejected with node and field diagnostics and no other implicit coercion applies

### Requirement: Resolved values receive execution checks
Execution SHALL retain existing environment and provider checks after secret resolution. Deferred schema constraints SHALL be checked against resolved values before the affected resource is used. Diagnostics SHALL NOT reveal resolved secret values.

#### Scenario: Invalid referenced value
- **WHEN** an environment reference resolves to a value incompatible with its declared field
- **THEN** execution reports the node and parameter without displaying the secret value or using the affected resource

### Requirement: Schema checks preserve execution data contracts
Shared parameter validation SHALL preserve existing PyArrow operator inputs, outputs, metadata counters, and feature propagation semantics. Runtime-injected fields SHALL remain available to operators without being interpreted as unknown authored parameters.

#### Scenario: Existing compiled flow
- **WHEN** a valid compiled flow includes available-feature metadata and generated branch links
- **THEN** parameter validation accepts those internal fields and operators receive their existing runtime configuration and table contracts
