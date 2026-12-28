# Document set page

## ADDED Requirements

### Requirement: Set page layout
The UI SHALL provide `/ui/projects/:project_id/document-sets/:document_set_id` with the breadcrumb `Projects / <project> / <name>` and the About this asset panel, showing asset type, description, size, number of documents and pages, storage, retrieval of access control list, tags and the dates of creation and change. Description and tags SHALL be editable.

#### Scenario: Back to the project
- **WHEN** the user selects the project in the breadcrumb
- **THEN** the project page opens with the Document sets tab

#### Scenario: Tags keep other metadata
- **WHEN** a user changes the tags of a set whose metadata has other entries
- **THEN** the other entries are still there after the update

### Requirement: Ingestion, transformation and curation
The page SHALL show, per flow on the data card, the sources, the flow, the job and the latest run with its operators in order. A flow or run that still exists SHALL be a link. A deleted flow SHALL keep its recorded name without a link. Runs without a valid time SHALL never be shown as the latest while another run has one.

#### Scenario: Recorded flow
- **WHEN** the data card names a flow that exists
- **THEN** its name links to the flow page and the operators of the latest run are listed in recorded order

#### Scenario: Two flows wrote to the set
- **WHEN** the data card has two flows
- **THEN** both are shown with their own source, run and operators

#### Scenario: No recorded runs
- **WHEN** the data card has no flows
- **THEN** the section says that nothing was recorded

### Requirement: Output table
The page SHALL list each vector index and each entity table that the operators of the latest runs wrote, with name, type, store, connection and path. The type SHALL read Vector index or Entity table. The same output SHALL appear once. A missing value SHALL read as a dash.

#### Scenario: Vector store output
- **WHEN** an operator of the latest run has a derivative store without a list of entities
- **THEN** one row of the type Vector index shows its index name, store, connection and path

#### Scenario: Entity tables
- **WHEN** an operator of the latest run has a derivative store with two entities
- **THEN** two rows of the type Entity table show the name and path of each table and the store

#### Scenario: No entity tables written
- **WHEN** the list of entities of a derivative store is empty
- **THEN** that store adds no row

### Requirement: Data card
The page SHALL show curator, purpose, summary, language and collection criteria as cards and SHALL let a user edit each of them. Changing one value SHALL not change the others. A missing value SHALL read "No … added yet."

#### Scenario: Summary added
- **WHEN** a user adds a summary and the API accepts it
- **THEN** the card shows it and all other cards keep their values

### Requirement: Containing libraries
The page SHALL list the libraries of the project that contain the set, with name, description, number of sets and tags, and SHALL let a user add the set to further libraries of the project and remove it from selected ones.

#### Scenario: Set in two libraries
- **WHEN** two libraries contain the set
- **THEN** both are listed and link to their pages
