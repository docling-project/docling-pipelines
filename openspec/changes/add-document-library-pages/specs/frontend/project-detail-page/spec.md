# Project detail page

## ADDED Requirements

### Requirement: Project tabs
The page SHALL have the tabs Flows, Document sets and Document libraries below the project header. The `tab` query parameter SHALL name the open tab, and Flows SHALL open when it is missing or unknown. A tab SHALL load its data when it is first opened and SHALL keep it while the user switches tabs. Moving the focus between tabs with the arrow keys SHALL not open them.

#### Scenario: Reload keeps the tab
- **WHEN** a user opens the Document sets tab and reloads the page
- **THEN** the Document sets tab is open

#### Scenario: Back from a document set
- **WHEN** a user opens a document set from the Document sets tab and goes back
- **THEN** the Document sets tab is open

#### Scenario: Only the open tab loads
- **WHEN** a user opens `/projects/abc?tab=document-libraries`
- **THEN** the libraries are requested, and neither the flows nor the document sets are

### Requirement: Document sets and libraries of the project
The Document sets tab SHALL list the sets that a flow of the project wrote, and the Document libraries tab the libraries of the project. Each SHALL be a searchable, paginated table whose names link to the page of that item in the project. Loading, empty and failed states SHALL be distinct, and a failed list SHALL offer a retry.

#### Scenario: Open a library
- **WHEN** a user selects a library name in the table
- **THEN** the page of that library opens in the same project

#### Scenario: More items than one request returns
- **WHEN** the project has more libraries or sets than one API page holds
- **THEN** all of them can be reached and found by search

#### Scenario: No document sets yet
- **WHEN** no flow of the project wrote a document set
- **THEN** the tab says that a flow with a Document Set operator creates them

#### Scenario: No libraries yet
- **WHEN** the project has no libraries
- **THEN** the tab explains what a library is and offers to create one

### Requirement: Create a library in the project
The Document libraries tab SHALL offer a dialog that creates a library in the project from a name, an optional description and an optional purpose. The dialog SHALL apply the limits of the API before sending and SHALL stay open with the message of the API when the request fails.

#### Scenario: Library created
- **WHEN** the API accepts the new library
- **THEN** the library belongs to the project and its page opens

#### Scenario: Name already used
- **WHEN** the API rejects the name
- **THEN** the dialog stays open, keeps the entries and shows why

## MODIFIED Requirements

### Requirement: Flows fetch triggered by project availability
The page SHALL fetch flows for the project via `GET /api/flows?project_id=:id` as soon as the project is available in the store and the Flows tab was opened. The flows SHALL be stored in the Redux flows store. Navigating back to the same project SHALL reuse cached rows; the Refresh button triggers a full re-fetch.

#### Scenario: Flows fetched when project is available
- **WHEN** the project object becomes available in the store and the Flows tab is open
- **THEN** `GET /api/flows?project_id=:id` is called and results are written to the Redux flows store

#### Scenario: Refresh triggers full re-fetch
- **WHEN** the user clicks Refresh in the flows table toolbar
- **THEN** `GET /api/flows?project_id=:id` is called again and the table updates

### Requirement: Flow count kept in sync
After each flows fetch completes, if the project's `flowCount` does not match the number of fetched flows, the page SHALL update `flowCount` in the Redux store to match the authoritative list. Until the Flows tab was opened, the page SHALL show the count that the API returned with the project.

#### Scenario: Flow count corrected after fetch
- **WHEN** the flows fetch completes and `project.flowCount !== flows.length`
- **THEN** `setProject` is dispatched with the corrected `flowCount`

#### Scenario: Another tab is opened first
- **WHEN** a user opens the Document sets tab of a project with five flows directly
- **THEN** the header shows five flows
