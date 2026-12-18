# Design

## Context

See the [proposal](proposal.md) for the behavioral contract.

`ReadOnlyCanvas` owns the panel state (`logsPanelVisible`, `selectedNodeId`, `activeTabIndex`) and
renders `RunSidePanel`, which renders `JobRunLogs` and `NodeSummary`. The run-level message already
reaches the UI as `job_stats.message`.

## Decisions

- **Banner condition**: status is `Failed` or `CompletedWithErrors` and the trimmed
  `job_stats.message` is not empty. The banner checks the message only. The Run error section can
  also use `error_logs` and a failed node error, so it can appear without a banner, but the banner
  never offers a **View** that leads to an empty section. No generic fallback text is shown.
- **Status check**: `isRunFailureStatus()` in `constants/jobRunStatus.ts` is the single check for
  these two statuses. It is case-insensitive and used by the banner, the Run error lookup and the
  failed-no-sequence handling in `JobRunLogs` and `RunSidePanel`.
- **Run error source order**: `getRunErrorMessage()` in `lib/helpers/runError.ts` returns
  `job_stats.message`, then `error_logs`, then the `error` of the first node that failed or has
  failed documents. The node error is shown as stored, without a prefix.
- **Banner component**: `RunFailedBanner` is a Carbon `ActionableNotification` rendered inside the
  top-panel content, after `RunStatusTopPanel`. Because it is part of the top panel, it follows the
  panel when it is minimized or resized and needs no DOM measuring. When the logs panel is open the
  banner is narrowed to the width of the remaining canvas.
- **View action**: `ReadOnlyCanvas` keeps a numeric `runErrorScrollToken`. **View** opens the panel,
  selects the Log tab and increments the token. `JobRunLogs` scrolls the Run error accordion item
  into view, then calls `onRunErrorScrolled`, and `ReadOnlyCanvas` resets the token to 0. The request
  is therefore consumed once and does not replay when the Log tab is shown again. A pending request
  takes priority over the selected-node scroll.
- **Tab order**: Node summary and output is index 0 and Log is index 1. When the run failed with no
  node sequence the Node summary tab is hidden, so `RunSidePanel` treats the active tab as Log in
  that case. Without this the panel would open on an empty tab. The tabs carry `tablist`, `tab` and
  `aria-selected` roles.
- **Empty state**: `NodeSummary` renders `NoDataEmptyState` from `@carbon/ibm-products` when the node
  has no metadata rows and either has no stats or has a `Failed`, `Skipped`, `CompletedWithErrors` or
  `Canceled` status. A `Completed` node with no rows shows nothing, because the text points the user
  to failure details.
- **Icon**: the Run error icon is a custom line-art SVG (`RunErrorIcon`) that matches the design
  drawing. Carbon has no equivalent icon.
- **Colors**: the banner uses Carbon's error notification styling.

## Risks / Trade-offs

- A run can end `CompletedWithErrors` with an empty message. It then shows no banner. The fix belongs
  in the backend and is out of scope here.
