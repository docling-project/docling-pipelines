# Document library page

## ADDED Requirements

### Requirement: Page layout
The UI SHALL provide `/ui/projects/:project_id/document-libraries/:library_id` with the breadcrumb `Projects / <project> / <name>`, and two icon buttons at the top right: one for the About this asset panel and one for the chat panel. Each button SHALL open and close its panel at the right, and one panel SHALL be open at a time. An unknown library SHALL show a not-found page and any other error SHALL offer a retry.

#### Scenario: Deep link
- **WHEN** a user opens the address of a library directly
- **THEN** the library is loaded and its details are shown

#### Scenario: Back to the project
- **WHEN** the user selects the project in the breadcrumb
- **THEN** the project page opens with the Document libraries tab

#### Scenario: Close the panel
- **WHEN** the user closes a panel
- **THEN** the content uses the full width and focus returns to the button of that panel

#### Scenario: Expand the chat
- **WHEN** the user expands the chat panel
- **THEN** the chat fills the page below the breadcrumb, and a button brings back the page beside it with the same transcript

#### Scenario: Switch between panels
- **WHEN** the user opens the About this asset panel during a chat and then the chat again
- **THEN** the transcript is still there and a running question went on

### Requirement: Library details
The page SHALL have a collapsible Details section with cards for purpose, final size and original size. A value that is missing SHALL read "No … added yet." instead of being left out or guessed. Purpose SHALL be editable in place.

#### Scenario: Purpose is added
- **WHEN** a user adds a purpose and the API accepts it
- **THEN** the card shows the new text without a page reload

#### Scenario: Update fails
- **WHEN** the API rejects a change
- **THEN** the old value stays, the entry is kept in the dialog and the reason is shown

### Requirement: Document sets of the library
The page SHALL have a collapsible Document sets section with a chart of the ten sets with the most documents and a searchable table with name, description, documents, tags and retrieval of access control list. The access value SHALL read Enabled, Disabled or Unknown. The chart SHALL be left out when no set has documents.

#### Scenario: Chart and table
- **WHEN** a library has twelve sets with documents
- **THEN** the chart shows the ten largest and the table lists all twelve

#### Scenario: Unknown access state
- **WHEN** the API returns null for the access flag
- **THEN** the table reads Unknown and not Disabled

### Requirement: Add and remove document sets
A user SHALL be able to add sets from a dialog that lists only sets of the project outside the library, and to remove selected sets after a confirmation. Removing SHALL state that the set itself is kept. The table SHALL change only after the API confirmed.

#### Scenario: Add two sets
- **WHEN** a user selects two sets and confirms
- **THEN** one request adds both and the table and chart show them

#### Scenario: Remove fails
- **WHEN** the API rejects the removal
- **THEN** the sets stay in the table and an error is shown

### Requirement: About this asset panel of a library
The panel SHALL show the asset type, description, total size, number of document sets, tags and creator. Description and tags SHALL be editable. The total size SHALL be the sum over the sets of the library, and a dash when the size of a set is not known.

#### Scenario: Set of another project
- **WHEN** the library holds a set that no flow of the project wrote
- **THEN** the table lists the set and the total size reads as a dash

#### Scenario: Tag added
- **WHEN** a user adds a tag and the API accepts it
- **THEN** the panel shows the tag

### Requirement: Permissions
Controls that change a library or a set SHALL follow the same permission rules as the controls for flows and projects: a user who may not change the item sees the control disabled with the reason.

#### Scenario: Viewer
- **WHEN** a user without the right to change items opens the page
- **THEN** all content is readable and every edit, add and remove control is disabled with a reason
