# Design

## Context

The REST API already returns what the pages need: libraries with their set IDs, sets with totals, and the data card with
sources, flows, jobs, runs, operators and stores. Libraries and sets do not belong to a project.

## Decisions

### Libraries get their own place in the navigation

Neither a library nor a set has a project ID, so the breadcrumb is `Document libraries / <name>`. A project level can be
added when the API knows the project.

### Carbon AI Chat instead of a chat of our own

`@carbon/ai-chat` is Carbon's chat component. Its reasoning steps open while the agent works and close when the answer
arrives. It also brings Markdown tables, keyboard support, screen reader messages and automatic scrolling, which a chat of
our own would have to repeat. It is loaded when the chat is first opened, so other pages do not grow.

Alternative: Carbon's text area and tiles with `react-markdown`. That needs four dependencies and our own code for steps,
scrolling and focus.

### The chat is a side panel

The chat opens at the right, next to the documents and sets it is about, from an icon beside the info button. The two panels
share the place. The chat stays mounted while it is hidden, so that looking at the asset details does not end a question. Long answers and wide
tables need more room, so a button lets the chat fill the page. It starts beside the page, because most questions are short.

### Steps come from the poll

The page polls once a second and maps `agent_trace` to reasoning steps. The title holds `reason`
and what the agent does. A step has no content to open, because the reason is what a reader looks for. When no step is running, the model is deciding, so the page shows "Thinking". No streaming endpoint is
needed.

### Text from the model and from documents is not trusted

`reason`, `generated_text`, passages and table cells can repeat text from a document. The chat runs with
`shouldSanitizeHTML`. Everything except the answer itself is escaped, so that it is shown as plain text. Remote images in an
answer are not loaded, because their address could carry document text to another server.

### The transcript lives in memory

Questions and answers can contain confidential text, so nothing is written to browser storage. The agent has no memory of
earlier questions, and the page says so.

### Containing libraries are found in the library list

There is no route from a set to its libraries, but every library lists its set IDs. The page filters that list.

## Risks

- The metadata of a set is replaced as a whole when it is updated. The page reads the set again right before it changes the
  tags. Two people who edit at the same moment can still overwrite each other.
- Business terms, classifications and lineage are not shown, because the product does not store them.
- The dates of a library are not shown, because the API does not return them.
