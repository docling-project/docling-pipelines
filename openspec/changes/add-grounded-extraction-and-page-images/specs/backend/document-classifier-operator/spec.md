# Spec Delta

## ADDED Requirements

### Requirement: Extracted text stays in the classifier
When the input has no content column, `DocumentClassifierOperator` SHALL use the text it extracts for classification only. It SHALL NOT add that text, or a page count, to its output table. Later nodes convert the documents themselves.

#### Scenario: Output columns
- **WHEN** a PDF without a content column is classified
- **THEN** the output has the input columns and the classification columns only

#### Scenario: Blank document
- **WHEN** the text extracted from a document is blank
- **THEN** the document is recorded in `skipped_docs`, as before this change
