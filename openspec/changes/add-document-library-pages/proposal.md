# Proposal

## Why

Document sets and document libraries exist only in the REST API. A user can run a flow that fills a document set, but the
UI cannot show the set, group sets into a library, or ask the library a question.

The agent of `add-retrieval-agent` needs several seconds to a minute for an answer and reports each step while it works.
Without a page that shows those steps, the user looks at a spinner.

## What Changes

- **Document libraries page.** Lists all libraries and all document sets, and creates a library.
- **Document library page.** Details, a chart of the largest sets, a table to add and remove sets, and a chat panel
  that opens from an icon at the top right.
- **Document set page.** Where the documents came from, which operators ran, where the output was written, the data card
  and the libraries that contain the set.
- **"About this asset" panel** on both pages, with description, size, tags and dates.
- **Chat with the library** in Carbon AI Chat. It shows each step of the agent and why the agent takes it, then the
  answer and its sources.
- **BFF routes** for libraries, sets, data cards and the two agent routes.

## Impact

- `frontend/` only. No REST API changes.
- One new pair of dependencies: `@carbon/ai-chat` and its peer `@carbon/web-components` (both Apache-2.0).
- Depends on `add-document-set-data-card` and `add-retrieval-agent`.
