# Spec Delta

## Purpose

Relays every Slack Socket Mode envelope into Kafka durably. The bridge acknowledges Slack only after the record is
safely stored and does no interpretation of message content.

## ADDED Requirements

### Requirement: Acknowledge Slack only after durable delivery
The bridge SHALL acknowledge a Socket Mode envelope to Slack only after Kafka confirms delivery of that envelope's record to `slack.raw`. The producer SHALL use `acks=all` with idempotence enabled and a delivery timeout short enough to fit Slack's three second acknowledgement window.

#### Scenario: Delivery succeeds
- **WHEN** Kafka confirms the record for an envelope
- **THEN** the bridge acknowledges that envelope to Slack

#### Scenario: Delivery fails or times out
- **WHEN** delivery reports an error or exceeds the delivery timeout
- **THEN** the bridge does not acknowledge the envelope, so Slack redelivers it

### Requirement: Broker outage does not crash the bridge
While Kafka is unreachable the bridge SHALL keep running, SHALL NOT acknowledge envelopes, and SHALL resume producing when Kafka returns, without a restart.

#### Scenario: Outage and recovery
- **WHEN** Kafka becomes unreachable and later recovers
- **THEN** no envelope is acknowledged during the outage, the process stays up, and envelopes redelivered by Slack are produced after recovery

### Requirement: Redelivered envelopes are relayed unchanged
The bridge SHALL relay a redelivered or reconnect-replayed envelope exactly as a new one and SHALL NOT deduplicate. Deduplication belongs to downstream services.

#### Scenario: Same envelope arrives twice
- **WHEN** Slack delivers an envelope again after a reconnect
- **THEN** a second record is produced and the redelivery headers reflect Slack's `retry_num` and `retry_reason`

### Requirement: Graceful shutdown and liveness
On termination the bridge SHALL stop receiving, flush pending deliveries, and leave undelivered envelopes unacknowledged. Its liveness signal SHALL report unhealthy when the Socket Mode connection is lost beyond a configured period or the producer cannot deliver.

#### Scenario: Termination with pending deliveries
- **WHEN** the process receives a termination signal with deliveries in flight
- **THEN** pending deliveries are flushed first and any envelope whose delivery did not complete is not acknowledged

#### Scenario: Connection lost
- **WHEN** the Socket Mode connection stays down past the configured period
- **THEN** liveness reports unhealthy so the orchestrator restarts the service
