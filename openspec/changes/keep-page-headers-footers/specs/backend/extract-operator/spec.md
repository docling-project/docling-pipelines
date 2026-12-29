# Spec Delta

## ADDED Requirements

### Requirement: Page headers and footers in extracted content

The `docling_library` and `docling_serve` text extraction providers SHALL accept the boolean `keep_page_headers_footers` in `provider_config`, with the default `false`. When it is `true`, text that Docling places outside the document body SHALL be part of the primary content and of every requested additional format, in reading order.

#### Scenario: Setting is omitted
- **WHEN** a document with a page footer is extracted without `keep_page_headers_footers`
- **THEN** the Markdown content SHALL NOT contain the footer, as before this setting existed

#### Scenario: Footer is kept with the local library
- **WHEN** a document with a page footer is extracted with `docling_library` and `keep_page_headers_footers: true`
- **THEN** the primary content and each additional format SHALL contain the text of the footer

#### Scenario: Footer is kept with a remote server
- **WHEN** a document with a page footer is extracted with `docling_serve` and `keep_page_headers_footers: true`
- **THEN** the primary content and each additional format SHALL contain the text of the footer
- **AND** a `content_json` column SHALL be produced only if `additional_formats` contains `"json"`

#### Scenario: DocLang content is chunked
- **WHEN** `doc_format` is `"doclang"` and a document is extracted with `keep_page_headers_footers: true`
- **THEN** the text of a page footer SHALL also be part of the chunks that the `hybrid` chunker creates from it

### Requirement: Missing structure from the remote server

When `keep_page_headers_footers` is `true` and docling-serve returns no usable JSON document, the extraction of that document SHALL fail with an error that names the setting. It SHALL NOT return content without the page headers and footers.

#### Scenario: Server returns no JSON
- **WHEN** docling-serve returns only Markdown for a document and `keep_page_headers_footers` is `true`
- **THEN** the document SHALL be recorded as failed and the error SHALL contain `keep_page_headers_footers`

### Requirement: Left out lines are logged

When `docling_library` leaves page headers or footers out of a document, it SHALL log the number of lines at `INFO`. The log entry SHALL NOT contain their text.

#### Scenario: Two footer lines are left out
- **WHEN** a document with two footer lines is extracted without `keep_page_headers_footers`
- **THEN** one log entry SHALL state that 2 lines were left out and SHALL NOT contain the text of the lines
