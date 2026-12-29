# Design rules for the web UI

Read this before you build or change UI in `frontend/`. Each rule comes from a correction in a review.

## Surfaces

- **Always use Carbon components and tokens. Improve the layout and the behavior, not the visual style.**
  Why: every page should look like part of the same app.

## Spacing & layout

- **List what belongs to a project inside that project, never on a global page.** This includes flows, document sets and
  document libraries.
  Why: a document set is the output of a flow, and the flow belongs to a project.
- **Stack the content of a side panel in one column and offer a button that expands the panel. Never squeeze a wide
  layout into it.**
  Why: narrow columns break tables and text.

## Interaction

- **A finished step in the chat that found something always opens its result below the step, also while the agent is
  still working.** Steps that are running, failed or found nothing never look clickable.
  Why: people want to check a result where they see it.
- **An answer that comes from data always shows its evidence: the rows, and the SQL statement one click away.**
  Why: an answer that cannot be checked is hard to trust.

## Copy

- **Never show a raw ID. Show the name, or a neutral label when there is none.**
  Why: users do not know the ID of a document, only its name.
- **Say in plain words what an agent does and why. Never show the name of a tool.**
  Why: the user should be able to follow the work and stay engaged.
