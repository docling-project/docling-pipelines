# Document libraries page

## ADDED Requirements

### Requirement: Lists of libraries and document sets
The UI SHALL provide `/ui/document-libraries`, reachable from the header, with a Document libraries tab and a Document sets tab. Each tab SHALL show a searchable, paginated table whose names link to the page of that item. Loading, empty and failed states SHALL be distinct, and a failed list SHALL offer a retry.

#### Scenario: Open a library
- **WHEN** a user selects a library name in the table
- **THEN** the page of that library opens

#### Scenario: More items than one request returns
- **WHEN** there are more libraries or sets than one API page holds
- **THEN** all of them can be reached and found by search

#### Scenario: Nothing exists yet
- **WHEN** there are no libraries
- **THEN** the tab explains what a library is and offers to create one

### Requirement: Create a library
The page SHALL offer a dialog that creates a library from a name, an optional description and an optional purpose. The dialog SHALL apply the limits of the API before sending and SHALL stay open with the message of the API when the request fails.

#### Scenario: Library created
- **WHEN** the API accepts the new library
- **THEN** the page of the new library opens

#### Scenario: Name already used
- **WHEN** the API rejects the name
- **THEN** the dialog stays open, keeps the entries and shows why
