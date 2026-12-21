# Spec Delta

## ADDED Requirements

### Requirement: Parameter preflight precedes runtime resource initialization
After the existing cancellation check, execution SHALL validate the final merged effective built-in operator parameters (flow `global_config`, saved node configuration, and job-run overrides) before initializing operator resources. Parameter failures SHALL identify the node and field. Once `error` mode is active, `disable_validation` SHALL NOT bypass mandatory parameter checks; during the transition release, `validation.strict_parameter_mode` (`warn` default | `error`) SHALL control enforcement.

#### Scenario: Invalid value before vector connection
- **WHEN** a flow contains an invalid built-in parameter and its vector database is unavailable
- **THEN** execution reports the parameter error before connecting to that database or running an operator

#### Scenario: Already cancelled
- **WHEN** the job run is already cancelling before execution
- **THEN** existing cancellation handling aborts execution before parameter preflight

#### Scenario: Graph validation disabled
- **WHEN** a flow disables graph validation and supplies an invalid built-in parameter
- **THEN** mandatory parameter preflight still rejects that parameter while the configured graph-validation bypass remains effective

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

#### Scenario: Warn-first transition mode for saved flows
- **WHEN** execution preflight runs in `warn` mode on a saved flow (including a flow with `disable_validation=True`) containing a strict parameter violation
- **THEN** execution logs structured diagnostics identifying the node, field, and `disable_validation` deprecation notice without aborting the run

### Requirement: Stored flows can be audited offline
The CLI SHALL provide an offline stored-flow audit check (`docling-pipelines --audit-stored-flows`) that scans flows persisted in the configured asset repository (`local`, DuckDB, or PostgreSQL) using the shared pure validation service without executing or mutating stored flows. Stored flow definitions in both Authoring and Elyra format SHALL be audited.

#### Scenario: Audit persisted flows before enabling strict mode
- **WHEN** an operator runs `docling-pipelines --audit-stored-flows` against a `local`, DuckDB, or PostgreSQL repository containing a saved flow with an unknown key or invalid parameter type
- **THEN** the audit reports the flow identifier/name and all node/field parameter violations without executing operators or modifying stored records

#### Scenario: Audit covers both stored formats
- **WHEN** the configured repository holds one flow stored in Authoring format and one stored in Elyra format, each with an invalid parameter
- **THEN** the audit reports both flows, identifies each flow's format, and reports the same node/field diagnostics for equivalent invalid parameters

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
