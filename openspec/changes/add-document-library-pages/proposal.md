# Proposal

## Why

Document sets and document libraries exist only in the REST API. A user can run a flow that fills a document set, but the
UI cannot show the set, group sets into a library, or ask the library a question.

A flow belongs to a project, a document set is the output of that flow, and a library holds sets. Users will look for all
three in the project.

The agent of `add-retrieval-agent` needs several seconds to a minute for an answer and reports each step while it works.
Without a page that shows those steps, the user looks at a spinner.

## What Changes

- **Project page.** Gets the tabs Flows, Document sets and Document libraries. The Flows tab is the page as it was. The
  other two list the sets and libraries of the project, and a library is created there.
- **Document library page.** Details, a chart of the largest sets, a table to add and remove sets, and a chat panel
  that opens from an icon at the top right.
- **Document set page.** Where the documents came from, which operators ran, where the output was written, the data card
  and the libraries that contain the set.
- **"About this asset" panel** on both pages, with description, size, tags and dates.
- **Chat with the library** in Carbon AI Chat. It shows each step of the agent and why the agent takes it, then the
  answer and its sources.
- **Addresses inside the project** for the pages of a library and a set, so that the way back leads to the project.
- **BFF routes** for libraries, sets, data cards and the three agent routes. The two lists take the ID of a project.

## Impact

- `frontend/` only. It needs three things from the REST API: `container_id` as a filter of both lists, as a value for a new
  library, and in the library responses.
- One new pair of dependencies: `@carbon/ai-chat` and its peer `@carbon/web-components` (both Apache-2.0).
- Depends on `add-document-set-data-card` and `add-retrieval-agent`.
