# Proposal

## Why

When a pipeline run fails for a reason that belongs to the run and not to a single node (for example a
micro-batch that times out), the read-only run page does not say so. The top panel shows the failed
status, but the cause is only reachable by opening the logs panel and reading the per-node logs, and
the run-level message from `job_stats.message` is not shown there at all when the run has a node
sequence. A node that finishes without producing any output also shows a bare "No metadata" line,
which does not tell the user where to look next.

## What Changes

- When the run status is `Failed` or `CompletedWithErrors` and `job_stats.message` is not empty, the
  read-only canvas shows a "Run failed" banner below the run status panel, with a **View** action.
  **View** opens the logs panel on the Log tab and scrolls to the Run error section.
- The Log tab shows a collapsible "Run error" section, first in the list, when the run has an error
  message. The message comes from `job_stats.message`, then `error_logs`, then the `error` of the
  first failed node. When none of these has content, no Run error section and no banner are shown.
- The run side panel gets an "Execution Details" title, and its tabs are renamed and reordered:
  "Node summary and output" first, "Log" second. The "Download log" button moves into the Log tab.
- Clicking a node opens the panel on the Node summary and output tab.
- A node with no output metadata shows a "No output available" empty state that points to the run
  logs, in place of the plain "No metadata" text. It is shown only for a node with no stats or with
  status `Failed`, `Skipped`, `CompletedWithErrors` or `Canceled`.
- A run with status `CompletedWithErrors` and no node sequence is handled like a failed run: the Log
  tab is enabled and shown.
- A node with status `Skipped` uses the warning style and icon instead of the neutral one.

## Capabilities

### New Capabilities

None

### Modified Capabilities

- `frontend/read-only-canvas`: adds the run-level failure banner and changes which tab a node click
  opens.
- `frontend/read-only-canvas/run-side-panel`: adds the Run error section and the node empty state,
  and modifies the tab structure, tab names and download button placement.

## Impact

This change is frontend-only. It does not change the backend API, the job stats payload, routing,
the BFF proxy, or permission handling. It uses fields the API already returns
(`job_stats.message`, `job_stats.node_stats[*].error`, `error_logs`).

Affected frontend areas:
- `frontend/src/components/ReadOnlyCanvas/ReadOnlyCanvas.tsx` and its messages and styles
- `frontend/src/components/ReadOnlyCanvas/RunSidePanel/` (`RunSidePanel`, `JobRunLogs`, `NodeSummary`)
- `frontend/src/i18n/messages_en.json`, regenerated with `npm run extract:messages`
- unit tests under `frontend/tests/unit/components/ReadOnlyCanvas/`

## Non-goals

- This change does not make the backend fill `job_stats.message` when a node ends with
  `CompletedWithErrors`. A run that ends with an empty message shows neither the banner nor the
  Run error section.
- This change does not change how logs are polled, downloaded or stored.
