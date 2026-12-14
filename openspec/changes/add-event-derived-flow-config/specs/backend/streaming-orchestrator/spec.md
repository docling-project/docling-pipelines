# Spec Delta

## ADDED Requirements

### Requirement: Event-derived node configuration
Streaming execution SHALL replace `{{event.<name>}}` placeholders in any string value of a node's effective configuration with the value of that variable for the event being processed. Each node's own secret and environment references SHALL be resolved first, then placeholders substituted, and the result marked as already resolved so no later stage resolves it again. Substitution SHALL occur before operators are constructed, on an isolated copy of the flow.

#### Scenario: Placeholder resolved per event
- **WHEN** a saved flow's vector database node sets its target name to `slack_{{event.channel_id}}` and an event references channel `C0123`
- **THEN** that attempt's operator is built with target name `slack_C0123` and the saved flow still contains the placeholder

#### Scenario: Different events resolve independently
- **WHEN** two consecutive events reference different channels
- **THEN** each attempt resolves its own value and neither attempt sees the other's

#### Scenario: Stored secret reference beside a placeholder
- **WHEN** a node sets one field to a `vault://` secret reference and another to `slack_{{event.channel_id}}`
- **THEN** the secret resolves from the stored text and the other field receives the derived value

#### Scenario: Placeholder in a node that cannot be pre-resolved
- **WHEN** a placeholder appears in the configuration of a node whose operator resolves its own secrets in an isolated worker, or in the ingest node's provider configuration
- **THEN** the attempt fails before any operator runs with an error naming the node and stating that placeholders are not supported there

### Requirement: Available event variables
The variables available to placeholders SHALL be `routing_key`, `operation`, `event_id`, and every variable exposed by the configured source provider for the event's file reference. A placeholder naming any other variable SHALL fail the attempt before any operator runs.

#### Scenario: Unknown variable
- **WHEN** a node configuration contains `{{event.unknown}}`
- **THEN** the attempt fails before processing with an error naming the variable

#### Scenario: Provider variable
- **WHEN** the configured provider exposes `channel_id` for the event's file reference
- **THEN** `{{event.channel_id}}` resolves to that value

### Requirement: Derived values are literal
Values substituted for event placeholders SHALL be treated as literal text. They SHALL NOT be interpreted as secret references, environment references (`${NAME}` or `$NAME`), or further placeholders by any later resolution stage, including the operator constructor.

#### Scenario: Derived value looks like a secret reference
- **WHEN** a resolved variable value starts with `vault://`
- **THEN** it is used as literal text and no secret lookup is attempted for it, including when the operator is constructed

#### Scenario: Derived value looks like an environment reference
- **WHEN** a resolved variable value contains `${HOME}` or `$HOME`
- **THEN** it is used as literal text and is not expanded

### Requirement: Event variable values are restricted
Every value substituted for an event placeholder SHALL be one to 255 characters long and consist only of letters, digits, `_`, `-`, `.`, and `:`. A value outside that set SHALL fail the attempt before any operator runs, with an error that names the variable and does not echo the value. A provider that exposes a variable SHALL guarantee values inside the set or fail the lookup.

#### Scenario: Value with a path separator
- **WHEN** a variable resolves to a value containing `/` or `..` followed by a separator
- **THEN** the attempt fails before processing and the error names the variable only

#### Scenario: Value with a quote or space
- **WHEN** a variable resolves to a value containing a quote, space, or newline
- **THEN** the attempt fails before processing and no operator is built with it

#### Scenario: Empty value
- **WHEN** a variable resolves to the empty string
- **THEN** the attempt fails before processing

#### Scenario: Slack channel identifier
- **WHEN** `{{event.channel_id}}` resolves to `C0123ABCD`
- **THEN** the value is accepted and substituted
