# Spec Delta

## ADDED Requirements

### Requirement: Run error section
The Log tab SHALL show a collapsible "Run error" section, before the per-node sections, when the run has an error message, and SHALL NOT show it, or any generic replacement text, when it has none.

#### Scenario: Run error shown from the run message
- **WHEN** `job_stats.message` is not empty
- **THEN** the Log tab shows the Run error section, open, with that message and a copy button

#### Scenario: Error message source order
- **WHEN** the run message is empty
- **THEN** the message is taken from `error_logs`, and when that is empty too, from the `error` of the first node that failed or has failed documents

#### Scenario: Run error falls back to a failed node error
- **WHEN** `job_stats.message` and `error_logs` are empty, the run status is a failed status, and a failed node has a non-empty `error`
- **THEN** the Run error section shows that node error

#### Scenario: No error message
- **WHEN** no message, `error_logs` or failed node error has content
- **THEN** the Log tab shows no Run error section

#### Scenario: Long message is truncated
- **WHEN** the error message is longer than the preview threshold
- **THEN** the section shows the truncated text and a "Show detailed logs" action that opens the full message

### Requirement: Node empty state
The Node summary and output tab SHALL show a "No output available" empty state that refers the user to the run logs when the selected node has no metadata and either has no stats or has a status of `Failed`, `Skipped`, `CompletedWithErrors` or `Canceled`.

#### Scenario: Node without output
- **WHEN** the selected node has no metadata rows and has no stats or one of the statuses above
- **THEN** the tab shows the "No output available" empty state

#### Scenario: Completed node without output
- **WHEN** the selected node has no metadata rows and its status is `Completed`
- **THEN** the empty state is not shown

#### Scenario: Node with output
- **WHEN** the selected node has metadata rows
- **THEN** the metadata table is shown and the empty state is not

## MODIFIED Requirements

### Requirement: Two-tab structure
The panel SHALL have an "Execution Details" title and provide two tabs, in this order: Node summary and output, and Log.

#### Scenario: Log Details tab shows node logs
- **WHEN** the user selects the Log tab
- **THEN** an accordion of per-node log sections is shown, one entry per node in the execution sequence, after the Run error section when there is one

#### Scenario: Node Summary tab shows selected node stats
- **WHEN** the user selects the Node summary and output tab and a node is selected
- **THEN** the selected node's execution statistics and metadata are shown

#### Scenario: Node Summary empty state when no node selected
- **WHEN** the Node summary and output tab is active and no node is selected
- **THEN** an empty state message is shown

### Requirement: Log Details tab disabled when no logs
The Log tab SHALL be disabled when the job run has no per-node execution sequence and the run status is neither `Failed` nor `CompletedWithErrors`. For those two statuses the tab stays enabled.

#### Scenario: Tab disabled with no node sequence on non-failed run
- **WHEN** the execution logs contain no node_sequence and the run status is not `Failed` or `CompletedWithErrors`
- **THEN** the Log tab is disabled and not interactive

#### Scenario: Tab enabled for failed run with no sequence
- **WHEN** the run status is `Failed` or `CompletedWithErrors` and node_sequence is empty
- **THEN** the Log tab is enabled and is the tab shown (the panel renders with whatever content is available)

### Requirement: Node Summary tab hidden for failed runs without sequence
The Node summary and output tab SHALL not be shown when the run status is `Failed` or `CompletedWithErrors` and the run has no per-node execution sequence.

#### Scenario: Node Summary hidden for failed no-sequence run
- **WHEN** the run status is `Failed` or `CompletedWithErrors` and node_sequence is empty
- **THEN** the Node summary and output tab is not rendered

### Requirement: Log download
The Log tab SHALL provide a "Download log" button that exports all node logs as a text file.

#### Scenario: Download creates a text file
- **WHEN** the user clicks the "Download log" button
- **THEN** a .txt file containing all node logs separated by section headers is downloaded

#### Scenario: Download button only on the Log tab
- **WHEN** the Node summary and output tab is active
- **THEN** no "Download log" button is shown
