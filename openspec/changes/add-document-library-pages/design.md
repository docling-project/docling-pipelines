# Design

## Context

The REST API already returns what the pages need: libraries with their set IDs, sets with totals, and the data card with
sources, flows, jobs, runs, operators and stores. A library names its project in `container_id`. A set has no project of its
own: the API finds the sets of a project through the flows that wrote them.

## Decisions

### Libraries and sets live in the project

They are results of the flows of a project, so the project page lists them in tabs next to the flows. The pages of a library
and a set are at `/projects/:project_id/document-libraries/:library_id` and
`/projects/:project_id/document-sets/:document_set_id`, with the breadcrumb `Projects / <project> / <name>`. The project in the
breadcrumb leads back to the tab that lists the item. There is no global list and no link in the header.

The project ID is in the path and not in the query, as it is for flows, because a set does not know its project. The same set
can be opened in each project that wrote to it.

### The open tab is in the address

`?tab=document-sets` and `?tab=document-libraries` name the tab, and without the parameter Flows is open. Switching a tab
replaces the history entry, so that Back leaves the project page in one step and returns to the same tab from a library or set.

A tab loads its data when it is first opened and stays mounted after that, so switching back is immediate and keeps the search.
Arrow keys only move the focus and Enter opens a tab, because otherwise passing a tab would load it.

### Everything on a page comes from its project

The dialog that adds sets to a library offers the sets of the project, and the page of a set lists the libraries of the
project. A library can still hold a set of another project when it was filled through the API. The library page lists that set
but does not know its size, so the total size is then a dash instead of a sum that is too small.

A flow on the data card links to the flow in its own project, because another project can write to the same set.

### Carbon AI Chat instead of a chat of our own

`@carbon/ai-chat` is Carbon's chat component. It brings Markdown tables, keyboard support, screen reader messages and automatic scrolling, which a chat of
our own would have to repeat. It is loaded when the chat is first opened, so other pages do not grow.

Alternative: Carbon's text area and tiles with `react-markdown`. That needs four dependencies and our own code for
scrolling and focus.

### The chat is a side panel

The chat opens at the right, next to the documents and sets it is about, from an icon beside the info button. The two panels
share the place. The chat stays mounted while it is hidden, so that looking at the asset details does not end a question. Long answers and wide
tables need more room, so a button lets the chat fill the page. It starts beside the page, because most questions are short.

### Steps come from the poll

The page polls once a second and lists `agent_trace`. When no step is running, the model is deciding, so the page shows
"Thinking". No streaming endpoint is needed.

The list is our own component, built from Carbon icons, type and colours. The reasoning steps of the chat take one plain
title, which they set in bold, so a dozen steps with their action and count became a wall of text. In our list the reason
is the text, the action is an icon, and the count stands at the right. Only the running step has the primary text colour.

### A step opens its own result

A reader who sees "12 passages" wants to see them, not wait for the answer. The poll carries only the counts, because it runs
every second and passages are long. So a step asks for its result when it is first opened. The result does not change after the
step is done, so it is kept and never requested again.

Only the row that has something to show is a button. The result reuses the table and the passages of the sources.
The list folds into one line when the run ends, except when a step is open: text that someone reads must not disappear.
The list announces new steps to screen readers. A result inside it is left out of that, because it would be read out in full.

### Text from the model and from documents is not trusted

`reason`, `generated_text`, passages and table cells can repeat text from a document. The chat runs with
`shouldSanitizeHTML`. Everything except the answer itself is escaped, so that it is shown as plain text. Remote images in an
answer are not loaded, because their address could carry document text to another server.

### The transcript lives in memory

Questions and answers can contain confidential text, so nothing is written to browser storage. The agent has no memory of
earlier questions, and the page says so.

### Entity tables are rows of the output table

A flow can write the extracted entities to tables and the chunks to a vector index. Both are results of the set, so they are in
one table, and a type tells them apart. A store with a list of entities holds tables, one row each. A store without that list is
a vector index, which is also true for cards that were recorded before the list existed.

### Containing libraries are found in the library list

There is no route from a set to its libraries, but every library lists its set IDs. The page filters the list of the project.

## Risks

- The metadata of a set is replaced as a whole when it is updated. The page reads the set again right before it changes the
  tags. Two people who edit at the same moment can still overwrite each other.
- A library that was created through the API without a project is not listed anywhere in the UI.
- Business terms, classifications and lineage are not shown, because the product does not store them.
- The dates of a library are not shown, because the API does not return them.
