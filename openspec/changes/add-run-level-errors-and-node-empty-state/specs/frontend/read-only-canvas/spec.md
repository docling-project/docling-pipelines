# Spec Delta

## ADDED Requirements

### Requirement: Run-level failure banner
The canvas SHALL show a "Run failed" banner below the run status panel when the run status is `Failed` or `CompletedWithErrors` and `job_stats.message` is not empty. The banner SHALL contain a **View** action that opens the logs panel on the Log tab and scrolls to the Run error section. The banner SHALL NOT be shown when the message is empty.

#### Scenario: Banner shown for a failed run with a message
- **WHEN** the run status is `Failed` and `job_stats.message` is not empty
- **THEN** the "Run failed" banner is shown with a **View** action

#### Scenario: Banner shown for a run completed with errors
- **WHEN** the run status is `CompletedWithErrors` and `job_stats.message` is not empty
- **THEN** the "Run failed" banner is shown with a **View** action

#### Scenario: No banner without a message
- **WHEN** the run status is `Failed` or `CompletedWithErrors` and `job_stats.message` is empty
- **THEN** no banner is shown

#### Scenario: View opens the Run error section
- **WHEN** the user clicks **View** on the banner
- **THEN** the logs panel opens on the Log tab and the Run error section is scrolled into view

## MODIFIED Requirements

### Requirement: Node click opens logs panel on the selected node
Clicking a node SHALL open the logs panel showing that node's data on the Node summary and output tab, or toggle between tabs if the panel is already open for the same node.

#### Scenario: Click on new node opens panel
- **WHEN** the user clicks a node that is not currently selected
- **THEN** the logs panel opens showing the Node summary and output tab for that node, whichever tab was active before

#### Scenario: Click on same node toggles tabs
- **WHEN** the user clicks the already-selected node with the panel open
- **THEN** the active tab index toggles between Node summary and output (index 0) and Log (index 1); note that when the run has failed with no node execution sequence, the Node summary and output tab is not rendered and the toggle has no visible effect
