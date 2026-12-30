# Spec Delta

## ADDED Requirements

### Requirement: Cooperative cancellation between nodes
The streaming graph engine SHALL accept a cancel signal and check it before starting each node. A cancelled run SHALL end with a cancellation error before the next node starts. The engine SHALL NOT interrupt a node that is already running.

#### Scenario: Cancel set before the next node
- **WHEN** the cancel signal is set while a node runs
- **THEN** that node finishes, the next node does not start, and the run ends with a cancellation error

#### Scenario: No cancel signal
- **WHEN** a run completes without a cancel signal
- **THEN** every node runs as before
