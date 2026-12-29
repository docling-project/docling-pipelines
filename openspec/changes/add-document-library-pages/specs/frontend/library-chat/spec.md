# Library chat

## ADDED Requirements

### Requirement: Ask the library
The chat panel SHALL send a question with the ID of the library to the agent route and poll about once a second until the run ends. One question SHALL run at a time. A library without document sets SHALL show a hint to add one instead of an input that cannot work. The page SHALL say that each question is answered on its own.

#### Scenario: Question answered
- **WHEN** a user sends a question and the run succeeds
- **THEN** the question, the steps and the answer appear in the chat

#### Scenario: Blank question
- **WHEN** the input holds only spaces
- **THEN** nothing is sent

### Requirement: Show what the agent does and why
While a run is pending, the chat SHALL show each step in order. A step SHALL show the reason that the agent gave, an icon for the action, and the number of passages or rows, without having to be opened. The running step SHALL stand out from the finished ones. When no step is running it SHALL show that the agent is thinking. The newest step SHALL stay in view until the user scrolls, clicks or moves through the chat.

#### Scenario: Step running
- **WHEN** a poll returns a running `query_tables` step with a reason
- **THEN** the chat shows the reason beside a spinner

#### Scenario: Between two steps
- **WHEN** all returned steps are done and the run is pending
- **THEN** the chat shows that the agent is thinking

#### Scenario: Answer arrives
- **WHEN** the run ends with an answer
- **THEN** the steps fold into one line with their number and the duration of the run, above the answer, and the user can open them again

#### Scenario: User reads further up
- **WHEN** the user scrolls up during a run
- **THEN** new steps are added without moving the view

#### Scenario: Unknown action
- **WHEN** a step has an action that the page does not know
- **THEN** it is shown with a general title and the chat keeps working

### Requirement: Open the result of a step
A finished step that found something SHALL be a button over its whole row that opens its result below the row, also while the run is pending. Every other step SHALL be plain text. The result SHALL load when it is first opened and SHALL then be kept. A new poll or the end of the run SHALL NOT close an open step, move the focus or reset its tab or scroll position.

#### Scenario: Step opened during a run
- **WHEN** the user opens a finished step while the agent works
- **THEN** its result appears below the row, and stays open while new steps are added below

#### Scenario: Table step
- **WHEN** the opened step queried tables
- **THEN** it shows the rows and the SQL statement in the same two tabs as the sources

#### Scenario: Search step
- **WHEN** the opened step searched the documents
- **THEN** it shows the name and the text of each passage in an area with its own scrollbar

#### Scenario: Run ends with an open step
- **WHEN** the run ends while a step is open
- **THEN** the list of steps stays unfolded

#### Scenario: Step without a result
- **WHEN** a step is running, has failed, found nothing or writes the answer
- **THEN** it cannot be opened and does not look as if it could

### Requirement: Loading and errors of a step result
The chat SHALL show a placeholder while the result of a step loads. When the request fails, it SHALL say so in the step and offer to try again. When the run is no longer known to the server, it SHALL say that the result is no longer available, without an offer to try again.

#### Scenario: Request fails
- **WHEN** the result of a step cannot be loaded and the user selects **Try again**
- **THEN** the result is requested again and the focus stays in the step

#### Scenario: Result expired
- **WHEN** the API answers 404
- **THEN** the step says that the result is no longer available

### Requirement: Answer and sources
The chat SHALL render the answer as Markdown and list its sources below: documents with name and text, and queried tables with their rows and SQL statement. The chat SHALL show documents by name, never by ID. Cited documents SHALL come first. Documents that were found but not cited SHALL be grouped below. A partial result SHALL be marked as incomplete with its notes in plain words. A finished run without an answer SHALL say so and still show the sources.

#### Scenario: Answer from a table
- **WHEN** the result holds SQL rows
- **THEN** the source is titled with the reason of its step and the number of rows, and has one tab for the rows, without IDs and empty columns, and one for the statement, which can be copied

#### Scenario: Greeting
- **WHEN** the result has the note `agent_no_question`
- **THEN** the chat asks in one line what the user would like to know, without sources or a notice

#### Scenario: Document cited from a table
- **WHEN** the answer cites a document that only a table row names
- **THEN** the citation is a number and the source shows the values of that row

#### Scenario: Partial result
- **WHEN** the status is `partial`
- **THEN** the answer appears with a notice that names what was left out

### Requirement: Untrusted text
Reasons, passages, document names and table values SHALL be shown as plain text. HTML in an answer SHALL not run, remote images SHALL not be loaded, and only `http` and `https` links SHALL work.

#### Scenario: Markup in a reason
- **WHEN** a reason contains an image tag, a script tag or a Markdown link
- **THEN** the characters are shown and nothing is loaded or run

#### Scenario: Remote image in an answer
- **WHEN** an answer contains a Markdown image with a remote address
- **THEN** the browser sends no request to that address

### Requirement: Errors and end of a session
The chat SHALL explain in plain words when the agent is turned off, when too many questions are running, when access is missing and when a result has expired, and SHALL let the user ask again. Leaving the page, a new session and a sign-out SHALL stop polling and clear the transcript. The transcript SHALL NOT be written to browser storage.

#### Scenario: Agent turned off
- **WHEN** the API answers `retrieval_agent_disabled`
- **THEN** the chat says that an administrator has to turn the agent on

#### Scenario: Late answer
- **WHEN** a result arrives after a new session was started
- **THEN** it does not appear in the new session

#### Scenario: Stop
- **WHEN** the user stops a running question
- **THEN** polling ends, the chat says that the question was stopped and a new one can be asked
