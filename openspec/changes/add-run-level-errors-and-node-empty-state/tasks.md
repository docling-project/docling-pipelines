# Tasks

## 1. Run-level failure banner

- [x] 1.1 Show the "Run failed" banner with a **View** action in `ReadOnlyCanvas` when the status is
  `Failed` or `CompletedWithErrors` and `job_stats.message` is not empty.
- [x] 1.2 Make **View** open the logs panel on the Log tab and scroll to the Run error section once.
- [x] 1.3 Render the banner as a Carbon `ActionableNotification` inside the top-panel content.
- [x] 1.4 Add `isRunFailureStatus()` and `getRunErrorMessage()` and use them in the banner and logs.

## 2. Run side panel

- [x] 2.1 Add the "Execution Details" title, rename the tabs to "Node summary and output" and "Log",
  reorder them, and move "Download log" into the Log tab.
- [x] 2.2 Show a collapsible Run error section in `JobRunLogs` only when an error message exists.
- [x] 2.3 Open the panel on the Node summary and output tab when a node is clicked, and show the Log
  tab when the Node summary tab is hidden.

## 3. Node empty state

- [x] 3.1 Show the "No output available" empty state in `NodeSummary` for a node with no metadata and
  no stats or a `Failed`, `Skipped`, `CompletedWithErrors` or `Canceled` status.
- [x] 3.2 Style `Skipped` nodes as warnings.

## 4. Verification

- [x] 4.1 Add unit tests for the banner, the View scroll, the Run error section, the empty state and
  the tab behavior.
- [x] 4.2 Run `npm run extract:messages`, `npx tsc --noEmit -p .`, `npx eslint` and the
  `ReadOnlyCanvas` unit tests in `frontend/`.
- [x] 4.3 Run `openspec validate add-run-level-errors-and-node-empty-state --strict`.
