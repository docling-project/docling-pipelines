# Spec Delta

## ADDED Requirements

### Requirement: Event placeholders are rejected outside streaming execution
A flow that contains event placeholders (`{{event.<name>}}`) SHALL fail with an explicit error when executed by the batch entrypoints (REST job runs, CLI, library). The check SHALL run in the batch entrypoints even when flow validation is disabled, and SHALL NOT run with the literal placeholder text as a configuration value. Save-time validation SHALL allow placeholders, because a flow with placeholders is a valid streaming flow.

#### Scenario: Batch run of a flow with a placeholder
- **WHEN** a flow containing `{{event.channel_id}}` is submitted as a batch job run
- **THEN** the run fails before execution with an error naming the placeholder and the node

#### Scenario: Batch run with validation disabled
- **WHEN** a flow containing a placeholder is submitted as a batch run whose configuration disables validation
- **THEN** the run still fails before execution with the same error

#### Scenario: Saving a flow with a placeholder
- **WHEN** a flow containing `{{event.channel_id}}` is saved
- **THEN** save-time validation accepts it

#### Scenario: Flow without placeholders
- **WHEN** a flow contains no event placeholders
- **THEN** batch validation behaves exactly as before
