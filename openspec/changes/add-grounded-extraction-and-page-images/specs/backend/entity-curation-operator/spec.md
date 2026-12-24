# Spec Delta

## Purpose

The entity-curation-operator capability transforms the entities extracted from each document into the target tables defined by its document class.

## ADDED Requirements

### Requirement: Entity input format
The operator SHALL accept each value of `entities_column` only as a JSON list of key-value records, and SHALL write `transformed_entities` as a JSON object as before. A value in any other format SHALL fail only its document.

#### Scenario: Key-value input
- **WHEN** `entities` holds key-value records with scalars, nested fields and table rows
- **THEN** each target column is filled from the record with the matching label, and table rows are in `table_row_index` order

#### Scenario: Empty list
- **WHEN** `entities` is `[]`
- **THEN** the document is curated without failing, and its target columns have no values

#### Scenario: No entities value
- **WHEN** `entities` is null or an empty string
- **THEN** the document is recorded in `skipped_docs`, as before this change

#### Scenario: Object from an older table
- **WHEN** a document's `entities` holds an object
- **THEN** that document is recorded in `failed_docs`, with a reason that says key-value records are expected and names the migration guide, and the others are curated

#### Scenario: Copied number
- **WHEN** a target column copies `quantity` without a transformation and its record holds `"5"`
- **THEN** `transformed_entities` holds `"5"`

#### Scenario: Transformed number
- **WHEN** a target column applies `to_number` to `total_amount` and its record holds `"4310.0"`
- **THEN** `transformed_entities` holds 4310.0

#### Scenario: Empty list in the source
- **WHEN** the extracted object had an empty list, which key-value records cannot represent
- **THEN** the field is treated as missing, and the document does not fail

#### Scenario: Malformed records
- **WHEN** one document's list contains an entry without `key.semantic_label`
- **THEN** that document is recorded in `failed_docs` and the others are curated
