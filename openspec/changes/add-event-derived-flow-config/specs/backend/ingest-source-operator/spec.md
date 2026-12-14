# Spec Delta

## ADDED Requirements

### Requirement: Reference variables exposed by a source provider
A source provider MAY expose named variables parsed from a file reference. The Slack provider SHALL expose `channel_id` for any reference of the form `slack://<channel_id>/<kind>/<key>[?thread_ts=<parent_ts>]`, where `<kind>` is `thread`, `message`, or `file`. One shared parser SHALL serve both this hook and the source adapter. A reference that does not parse SHALL fail the attempt without echoing credentials.

#### Scenario: Slack reference exposes the channel
- **WHEN** the Slack provider receives the reference `slack://C0123/message/1700000000.000100`
- **THEN** the variable `channel_id` is `C0123`

#### Scenario: Reference with a thread hint
- **WHEN** the Slack provider receives `slack://C0123/message/1700000000.000200?thread_ts=1700000000.000100`
- **THEN** the variable `channel_id` is `C0123` and the query does not affect the message key

#### Scenario: Malformed reference
- **WHEN** the Slack provider receives a reference that is not `slack://<channel_id>/<kind>/<key>` with an optional `thread_ts` query, has an unknown kind, or has a channel identifier outside the Slack format
- **THEN** the attempt fails before any operator runs and the error names the reference problem without credentials

#### Scenario: Provider with no variables
- **WHEN** the configured provider exposes no variables
- **THEN** only `routing_key`, `operation`, and `event_id` are available to placeholders
