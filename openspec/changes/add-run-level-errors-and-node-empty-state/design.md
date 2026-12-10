# Design

## Context

See the [proposal](proposal.md) for the behavioral contract.

`ReadOnlyCanvas` owns the panel state (`logsPanelVisible`, `selectedNodeId`, `activeTabIndex`) and
renders `RunSidePanel`, which renders `JobRunLogs` and `NodeSummary`. The run-level message already
reaches the UI as `job_stats.message`.

## Decisions

- **Banner condition**: status is `Failed` or `CompletedWithErrors` and the trimmed message is not
  empty. The banner and the Run error section share one rule, so the banner never offers a **View**
  that leads to an empty section. No generic fallback text is shown.
- **Run error source order**: `job_stats.message`, then `error_logs`, then the `error` of the first
  node that failed or has failed documents. The node error is shown as stored, without a prefix.
- **View action**: `ReadOnlyCanvas` keeps a numeric `runErrorScrollToken`. **View** opens the panel,
  selects the Log tab and increments the token. `JobRunLogs` scrolls to the Run error section when
  the token changes. A pending token takes priority over the selected-node scroll, and a node click
  resets it to 0 so it does not re-trigger.
- **Tab order**: Node summary and output is index 0 and Log is index 1. When the run failed with no
  node sequence the Node summary tab is hidden, so `RunSidePanel` treats the active tab as Log in
  that case. Without this the panel would open on an empty tab.
- **Banner position**: the banner is absolutely positioned and its top offset is measured from the
  run status panel, so it stays flush against the panel when the panel is minimized or resized. When
  the logs panel is open the banner is narrowed so it does not sit under the panel.
- **Empty state**: `NodeSummary` renders `NoDataEmptyState` from `@carbon/ibm-products` when the node
  has no metadata rows.
- **Icon**: the Run error icon is a custom line-art SVG (`RunErrorIcon`) that uses `currentColor`, so
  it follows the theme.
- **Colors**: the banner background uses the Carbon token `--cds-notification-background-error`.

## Risks / Trade-offs

- A run can end `CompletedWithErrors` with an empty message. It then shows no banner. The fix belongs
  in the backend and is out of scope here.
