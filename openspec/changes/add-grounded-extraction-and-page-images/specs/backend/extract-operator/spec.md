# Spec Delta

## ADDED Requirements

### Requirement: Token-budgeted entity extraction
LLM entity extraction SHALL NOT truncate document content. The operator SHALL accept `entity_extraction.max_input_tokens` (integer >= 1, default 4096) as the limit for the whole input of one LLM call. Content that fits SHALL be sent in one call, with the same markdown prompt as without a limit. Larger content SHALL be split into chunks and processed in order, one call per chunk.

#### Scenario: Document fits one call
- **WHEN** the prompt with the full document is within `max_input_tokens`
- **THEN** one LLM call is made for a usable reply, and its messages hold the full document and nothing about parts

#### Scenario: Long document is not truncated
- **WHEN** a document exceeds the budget and a schema field's value appears only in its last section
- **THEN** the document is processed in several calls and the output `entities` contains that value

#### Scenario: Table split between chunks
- **WHEN** a chunk starts with a row of a markdown table that began in an earlier chunk
- **THEN** the prompt repeats the header row and separator row of that table before the chunk

#### Scenario: No text is sent twice
- **WHEN** a chunk other than the first is sent
- **THEN** apart from a repeated table header, the prompt has no text of an earlier chunk, so no value is extracted twice because of the split

#### Scenario: Invalid budget
- **WHEN** `max_input_tokens` is 0, negative, a boolean, a string or a fraction
- **THEN** configuration validation fails and names the parameter

### Requirement: Input budget measurement
The operator SHALL measure the prompt overhead from the actual prompt and schema of the document, including the descriptions and formats of the fields and the note of a repeated request. When the overhead leaves fewer than 256 tokens for content, the operator SHALL use 256 content tokens per chunk and log a warning.

#### Scenario: Schema larger than the budget
- **WHEN** the prompt and schema alone take 5,000 tokens and `max_input_tokens` is 4096
- **THEN** the document is processed with 256 content tokens per call, and a warning names `max_input_tokens`

### Requirement: Merging entities across chunks
The operator SHALL merge chunk results without knowledge of the document domain: the first non-empty scalar wins, lists are concatenated in document order, and nested objects are merged field by field. Text of whitespace only is empty.

#### Scenario: Conflicting scalars
- **WHEN** chunk 1 returns `vendor: "ACME Corporation"` and chunk 3 returns `vendor: "ACME"`
- **THEN** the merged value is `"ACME Corporation"`

#### Scenario: Rows across chunks
- **WHEN** chunk 1 returns two line items and chunk 2 returns three
- **THEN** the merged list has five items in document order

### Requirement: Early stop
The operator SHALL skip the remaining chunks only when the schema has no list field and every scalar field, including nested ones, has a value other than `false`. This SHALL apply to all three supported schema formats (`fields`, `columns`, flat). Without a schema, or with a schema that declares no field, it SHALL process all chunks.

#### Scenario: Schema with a list is read to the end
- **WHEN** the schema contains a list field and all scalars are filled after chunk 1
- **THEN** the remaining chunks are still processed

#### Scenario: No schema
- **WHEN** a long document is extracted without a schema, or with an empty one, and chunk 1 returns values
- **THEN** all chunks are processed

### Requirement: Booleans across chunks
When chunk results are merged, a later `true` SHALL replace an earlier `false`, given as a boolean or as text, because `false` can mean that a chunk does not mention the topic. A `false` SHALL NOT replace a `true`.

#### Scenario: Boolean found in a later chunk
- **WHEN** the only field is `has_parking`, chunk 1 returns `false` and chunk 2 returns `true`
- **THEN** chunk 2 is processed, and the merged value is `true`

#### Scenario: Boolean not found in a later chunk
- **WHEN** chunk 1 returns `has_parking: true` and chunk 2 returns `false`
- **THEN** the merged value is `true`

### Requirement: Chunk failure handling
When a document is sent in several calls, a chunk whose call raises an error, or whose replies are both unusable, SHALL be logged and skipped. The document SHALL fail when no chunk gives a usable reply, or immediately when the error is classified as fatal. A document with some failed chunks SHALL succeed with the remaining results and SHALL be counted in the node metadata field `entities_partial_docs_count`, which is summed across batches.

#### Scenario: All chunks fail
- **WHEN** every LLM call for a paged document fails
- **THEN** the document is recorded in `failed_docs` with a reason, and not reported as a success with empty entities

#### Scenario: One chunk fails
- **WHEN** one of four chunks fails
- **THEN** `entities` holds the values from the other three, and `entities_partial_docs_count` increases by 1

### Requirement: Chunks without values
A chunk that gives an empty object, also to the repeated request, SHALL count as a chunk without values and not as a failed one. An empty object SHALL NOT count as a usable reply when the schema has fields.

#### Scenario: Chunk without any of the values
- **WHEN** chunk 1 returns values, and chunk 2 returns `{}` to both requests
- **THEN** the document succeeds with the values of chunk 1 and is not counted as partial

#### Scenario: No chunk gives a usable reply
- **WHEN** every chunk returns `{}` to both requests, for a schema with fields
- **THEN** the document is recorded in `failed_docs`

### Requirement: Unusable replies
A reply SHALL be unusable when it holds no JSON object, or when the schema has fields and the object holds none of its top-level fields. A field whose value is null counts as held. When a document fits one call and the reply to the repeated request is unusable too, the document SHALL fail. An unusable reply SHALL NOT appear in logs or failure reasons.

#### Scenario: Single call with two unusable replies
- **WHEN** a document fits one call and both replies are not valid JSON
- **THEN** the document is recorded in `failed_docs`, and not reported as a success with empty entities

#### Scenario: Only an inner object is returned
- **WHEN** a schema has the fields `total` and `lines`, and both replies for one of several chunks are an object with the columns of `lines`
- **THEN** that chunk counts as failed, because its values are lost

#### Scenario: Document holds none of the values
- **WHEN** the reply holds the requested fields and every value is null
- **THEN** no request is repeated, and the document succeeds

#### Scenario: Extraction without a schema
- **WHEN** no schema is given and the reply is `{}`
- **THEN** no request is repeated, and the document succeeds with no entities

### Requirement: Repeated request after an unusable reply
After an unusable reply, the operator SHALL send the request once more for the same document or chunk, with a note that asks for the complete JSON object. The repeated request SHALL NOT contain the unusable reply, and SHALL stay within `max_input_tokens`.

#### Scenario: Second reply is usable
- **WHEN** the first reply for a chunk is cut off, and the second one is a complete object
- **THEN** the values of the second reply are used, and the chunk does not count as failed

### Requirement: Deprecated max_doc_chars
The operator SHALL keep accepting `entity_extraction.max_doc_chars` as a deprecated parameter for at least two minor releases. It SHALL be read as a content budget of `ceil(max_doc_chars / 4)` tokens per call, in addition to the prompt overhead. `max_input_tokens` SHALL take precedence when both are set. Using `max_doc_chars` SHALL emit one deprecation warning per run that names the replacement.

#### Scenario: Document within the old limit
- **WHEN** a flow sets `max_doc_chars: 8000` and a document has 6,000 characters
- **THEN** one call is made with the prompt of a document that fits, and a deprecation warning names `max_input_tokens`

#### Scenario: Document beyond the old limit
- **WHEN** a flow sets `max_doc_chars: 8000` and a document has 20,000 characters
- **THEN** the whole document is processed in several calls

#### Scenario: Both parameters set
- **WHEN** a flow sets `max_doc_chars` and `max_input_tokens`
- **THEN** `max_input_tokens` is used and the warning says `max_doc_chars` is ignored

#### Scenario: Neither parameter set
- **WHEN** a flow sets neither parameter
- **THEN** `max_input_tokens` is 4096 and no deprecation warning is emitted

### Requirement: Layout data from Docling output
The operator SHALL read layout from Docling JSON for text items and table cells, using each cell's own `bbox` and the page of its table. It SHALL convert all boxes to PDF points with a top-left origin and 1-based page numbers. Missing or malformed layout SHALL NOT fail the document.

#### Scenario: Table cells are included
- **WHEN** a Docling document contains a table cell with text `Cement` and a `bbox`
- **THEN** the layout data contains the word `Cement` on the table's page at that position

#### Scenario: Bottom-left coordinates
- **WHEN** a box has origin `BOTTOMLEFT` on a page 842 points high, with `t=742` and `b=722`
- **THEN** the converted box has top 100 and bottom 120

#### Scenario: Malformed layout
- **WHEN** the Docling JSON of a document cannot be parsed
- **THEN** its entities are extracted from the content, its records have null boxes, and a warning is logged

### Requirement: Tables with several locations
A table cell in Docling output has a box but no page number of its own. When a table has locations on more than one page, the operator SHALL NOT assign its cells to a page. Their values SHALL be kept, with a null box and status `not_found`.

#### Scenario: One table item per page
- **WHEN** a table continues on the next page and Docling reports one table item for each page
- **THEN** each cell has the page number of its own item

#### Scenario: One table item with two pages
- **WHEN** one table item has a location on page 1 and one on page 2
- **THEN** no cell of that table gets a box or a page number, and its values are still extracted

### Requirement: Automatic layout collection
When a node runs text extraction and an entity adapter that supports page data, the operator SHALL obtain layout with both `docling_library` and `docling_serve` without user configuration. Raw Docling JSON SHALL be released after parsing unless the user listed `json` in `additional_formats`.

#### Scenario: Text-only node
- **WHEN** a node has no entity extraction and does not list `json`
- **THEN** no JSON is requested from Docling Serve or exported from the Docling library

#### Scenario: JSON not requested by the user
- **WHEN** layout was collected and `json` is not in `additional_formats`
- **THEN** the output table has no `content_json` column

### Requirement: Warning when layout is missing
When entities are extracted from documents without layout data, the operator SHALL log one warning per run that says the values have no page or box and how to enable layout. It SHALL NOT log one warning per document, and SHALL NOT use a separate record status.

#### Scenario: Markdown-only input
- **WHEN** 50 documents without layout data are processed
- **THEN** exactly one warning is logged, all documents succeed, and their records have null boxes and status `not_found`

#### Scenario: All documents have layout
- **WHEN** every document has layout data
- **THEN** the warning is not logged

### Requirement: Conversion after a classifier node
The operator SHALL convert the documents itself when the input has no `doc_column`, whichever node comes before it. It SHALL NOT take over text that a `DocumentClassifierOperator` extracted for its own use.

#### Scenario: Classifier before a grounding node
- **WHEN** a classifier node extracted the text of a PDF, and an Extract node with `docling_library`, no `provider_config` and an LLM entity provider follows
- **THEN** the Extract node converts the PDF, and its records have boxes

### Requirement: Entity-only nodes reuse extracted content
When the input table already contains the configured `doc_column` and the entity adapter supports page data, the operator SHALL skip text extraction, keep that content, and read layout from `content_json`, or from `<doc_column>_json` when the first is absent. Rows without usable layout SHALL be extracted from the content alone.

#### Scenario: Upstream node kept JSON
- **WHEN** an upstream node wrote `content` and `content_json`, and an entity-only node follows
- **THEN** the documents are not converted again and the values are grounded

#### Scenario: File type that this node could not convert
- **WHEN** the row has content, and its file type is not supported by the text provider of the entity-only node
- **THEN** the row is not skipped and its entities are extracted

#### Scenario: Upstream node did not keep JSON
- **WHEN** 50 rows have content but no layout column
- **THEN** entities are extracted for all rows, all boxes are null, and exactly one warning explains how to enable layout

#### Scenario: Binary-based entity adapter
- **WHEN** the entity provider is `docling`
- **THEN** its handling of input documents is unchanged

### Requirement: Entity grounding
When layout data is available, the operator SHALL locate each non-empty extracted scalar on the page and record its status, page, box and confidence in the key-value record of that value. Confidence SHALL be 1.0 for equal values and 0.85 for contained values. Values below 0.70 SHALL be `not_found` with a null page and box, and the value SHALL be kept.

#### Scenario: Value found
- **WHEN** `invoice_number: "INV-102"` is extracted and `INV-102` is printed on page 1
- **THEN** its record has status `found`, page number 1, confidence 1.0 and the box of that text

#### Scenario: Value reworded by the model
- **WHEN** an extracted value does not occur in the document
- **THEN** its record keeps the value and has status `not_found`

### Requirement: Grounding match rules
Numeric values SHALL be compared by numeric value, preserving sign and decimals. Containment SHALL match whole words only and SHALL require at least four alphanumeric characters. An equal match on any candidate page SHALL be preferred over a contained one. Candidate pages SHALL be those of the chunk that produced the value, when known.

#### Scenario: Decimals and signs are significant
- **WHEN** the extracted value is `1.75` and the page contains `175` but not `1.75`
- **THEN** the status is `not_found`

#### Scenario: Short value inside a longer token
- **WHEN** the extracted value is `5` and the page contains `2015` but no separate `5`
- **THEN** the status is `not_found`

#### Scenario: Thousands separators
- **WHEN** the extracted value is `4310.00` and the page shows `4,310.00`
- **THEN** the status is `found` with confidence 1.0

#### Scenario: Equal match on a later page
- **WHEN** the extracted value is `INV-1024`, page 1 contains only `INV-1024/A`, and page 2 contains `INV-1024`
- **THEN** the match on page 2 is reported with confidence 1.0

### Requirement: Grounding of formatted values
A currency or percent sign next to a number SHALL be ignored. A value in the form `YYYY-MM-DD` SHALL also equal a printed date for the same day in another notation, but only when the notation leaves no doubt about day and month. `true` and `false` SHALL NOT be searched and SHALL be `not_found`.

#### Scenario: Currency sign
- **WHEN** the extracted value is `1200.00` and the page shows `$1,200.00`
- **THEN** the status is `found` with confidence 1.0

#### Scenario: Date in another notation
- **WHEN** the extracted value is `2024-01-15` and the page shows `15 Jan 2024` or `01/15/2024`
- **THEN** the status is `found` with confidence 1.0, and the box covers the whole printed date

#### Scenario: Ambiguous date
- **WHEN** the extracted value is `2024-04-03` and the page shows only `03/04/2024`
- **THEN** the status is `not_found`

#### Scenario: Boolean value
- **WHEN** the extracted value is `true`
- **THEN** its record keeps the value and has status `not_found`, even when the word "true" is on the page

### Requirement: Page-aware chunks
When layout data is available and a document must be split, chunks SHALL be built from whole pages that keep their visual line and table layout, each introduced by `=== PAGE n ===`. A page that exceeds the content budget SHALL be split on line boundaries and SHALL keep its page number.

#### Scenario: Table content in paged prompts
- **WHEN** a long document with a table on page 7 is split
- **THEN** the chunk containing page 7 includes the text of the table's cells

#### Scenario: Oversized page
- **WHEN** one page is larger than the content budget
- **THEN** it is sent in several calls that all carry its page number, and no line is dropped

#### Scenario: No layout available
- **WHEN** a long document has no layout data
- **THEN** it is split by size, the prompt has no page markers, and `max_pages` has no effect

### Requirement: Page limit for entity extraction
The operator SHALL accept `entity_extraction.max_pages` (integer >= 1, default 1000) and SHALL limit entity extraction to the first `max_pages` pages when layout is available, without shortening the extracted text. Affected documents SHALL be counted in `entities_page_limited_docs_count`, which is summed across batches.

#### Scenario: Page limit
- **WHEN** a 20-page document is processed with `max_pages: 5`
- **THEN** only pages 1 to 5 are sent to the LLM, even if the full document would fit one call, `content` holds all 20 pages, and `entities_page_limited_docs_count` increases by 1

### Requirement: Entity output format
The operator SHALL write `<output_column>` (default `entities`) as a JSON string holding a list of key-value records, for every entity provider and whether or not layout data is available. A document without extracted values SHALL have an empty list. The operator SHALL NOT write an object to this column.

#### Scenario: Document with layout
- **WHEN** an LLM entity flow extracts `invoice_number: "INV-102"` from a PDF
- **THEN** `entities` is a list with a record whose `key.semantic_label` is `invoice_number` and whose `value.raw_text` is `INV-102`

#### Scenario: Document without layout
- **WHEN** a document has no layout data
- **THEN** `entities` is still a list, with null boxes, null page numbers and status `not_found`

#### Scenario: Docling entity provider
- **WHEN** the entity provider is `docling`
- **THEN** `entities` is a list of key-value records with null boxes, and not a list of pages

#### Scenario: Nothing extracted
- **WHEN** a document succeeds or is skipped with no extracted values
- **THEN** its `entities` value is `[]`

#### Scenario: No document was processed
- **WHEN** every document of the node is skipped or fails
- **THEN** the column is not added, as before this change

#### Scenario: Failed documents are removed
- **WHEN** the second of three documents fails text extraction
- **THEN** the remaining two rows each hold their own records

### Requirement: Page results of the docling entity provider
The `docling` entity provider returns one result per page. The operator SHALL merge them with the rules for chunks, also for booleans. Each record SHALL carry the number of the page its value came from, with a null box and status `not_found`. Page errors SHALL be logged. A document SHALL fail when no page gives data and at least one page has an error, and SHALL count in `entities_partial_docs_count` when some pages give data and others have an error.

#### Scenario: Two pages
- **WHEN** page 1 gives `invoice_number` and one line item, and page 2 gives one more line item
- **THEN** `entities` has records for the invoice number with page number 1 and for two table rows, the second with page number 2

#### Scenario: Boolean replaced by a later page
- **WHEN** page 1 gives `paid: false` and page 2 gives `paid: true`
- **THEN** the record holds `"true"` with page number 2

#### Scenario: All pages have errors
- **WHEN** every page returns text that is not valid JSON
- **THEN** the document is recorded in `failed_docs` with the page errors as the reason

#### Scenario: Blank page
- **WHEN** page 1 gives data and page 2 gives none, without an error
- **THEN** the document is not counted as partial

#### Scenario: Page result is not an object
- **WHEN** a page returns a JSON list instead of an object
- **THEN** that page counts as a page with an error, and the other pages are used

### Requirement: Expanded entity columns
The columns created by `expand_extracted_data` SHALL be built from the extracted object. For LLM providers, their names and values SHALL be the same as before this change.

#### Scenario: Expansion with key-value output
- **WHEN** `expand_extracted_data` is true and an LLM returns `total_amount: 4310.0`
- **THEN** the table has the same `entity_total_amount` column as before, and `entities` is a list of records

### Requirement: Key-value record content
Each record SHALL carry `key.semantic_label`, the value text, a `bbox` (`x`, `y`, `width`, `height`, `page_number`) or null, `page_number`, `confidence` and `status`. Cells of a list of objects SHALL also carry `group_id`, `table_id`, `table_name`, `table_row_index` and `table_col_index`. Nested values, inside or outside a cell, SHALL be separate records with a dotted label.

#### Scenario: Table cell
- **WHEN** the second line item has `amount: "175"`
- **THEN** its record has label `line_items.amount`, `table_name` `line_items` and `table_row_index` 1

#### Scenario: Nested value in a cell
- **WHEN** a line item contains `tax: {"rate": "5"}`
- **THEN** a record with label `line_items.tax.rate` and value `5` is written

#### Scenario: Table in a nested object
- **WHEN** the object has `vendor.contacts` with two entries that have an `email`
- **THEN** two records have label `vendor.contacts.email` and `table_name` `vendor.contacts`, with row indexes 0 and 1

#### Scenario: List in a cell
- **WHEN** the first line item has `codes: ["A", "B"]`
- **THEN** two records in row 0 of `line_items` have the labels `line_items.codes[0]` and `line_items.codes[1]`

#### Scenario: Rows with different fields
- **WHEN** row 0 has the field `a` and row 1 has the fields `b` and `a`
- **THEN** both rows have records for `a` with column index 0 and for `b` with column index 1

### Requirement: Values are text in key-value records
`value.raw_text` and `value.normalized_text` SHALL hold the value as text. Strings SHALL be unchanged. Numbers and booleans SHALL use their JSON spelling.

#### Scenario: Number and boolean
- **WHEN** the model returns `quantity: 5` and `paid: true`
- **THEN** the records hold `"5"` and `"true"`

### Requirement: Null values in key-value records
Null or empty scalars outside tables, and empty lists, SHALL have no record. Text of whitespace only SHALL be treated as empty. In a table, a cell that is null, empty or missing SHALL have a record with null value text and status `not_found`, so that every row has the same columns.

#### Scenario: Missing table cell
- **WHEN** the first line item has `description` and `amount` and the second has only `amount`
- **THEN** the second row has a `line_items.description` record with null value text and a null box

#### Scenario: Empty table cell
- **WHEN** the LLM returns `""` for the description of a line item
- **THEN** its record has null value text, not an empty string, and status `not_found`

#### Scenario: Blank text
- **WHEN** the LLM returns `"   "` for a field outside a table and for a table cell
- **THEN** the field has no record, and the record of the cell has null value text

### Requirement: Opt-in page images
The operator SHALL accept `text_extraction.page_images` (boolean, default false) for `docling_library` and `docling_serve`. When true, it SHALL store one PNG per rendered page under `results/{job_run_id}/{doc_uuid}/page_images/{page_no}.png`, with Docling's 1-based page numbers. Outside a job run, a generated identifier SHALL replace `job_run_id`. When false, requests, output columns and storage SHALL be unaffected.

#### Scenario: PDF with three pages
- **WHEN** a three-page PDF is processed with `page_images: true`
- **THEN** `1.png`, `2.png` and `3.png` exist under the document's prefix and `image_path` ends with `/page_images/*.png`

#### Scenario: Box matches image
- **WHEN** a value is grounded on page 2 and page images are stored
- **THEN** multiplying the box by `page_images_options.scale` gives the region of `2.png` that shows the value

#### Scenario: Feature is off
- **WHEN** `page_images` is false or absent
- **THEN** the Docling Serve request, the converter options and the output schema are the same as without this feature

#### Scenario: Job run with worker processes
- **WHEN** a job run converts documents with `use_processes: true`
- **THEN** all images are stored under the `job_run_id` of that run

#### Scenario: No job run
- **WHEN** the operator is used as a library without a job run
- **THEN** images are stored under a generated `adhoc-<uuid>` segment, and `image_path` refers to it

### Requirement: Page image output column
When page images are on, the operator SHALL add a string column `image_path` holding the glob for that document's images, relative to the storage root, or an empty string when it has none. Image bytes SHALL NOT appear in any output column.

#### Scenario: Document without pages
- **WHEN** a DOCX, Markdown, plain-text or audio document yields no page images
- **THEN** the document succeeds with `image_path` equal to an empty string

#### Scenario: JSON output requested too
- **WHEN** `page_images` is true and `json` is in `additional_formats`
- **THEN** `content_json` contains no page image data

### Requirement: Page image scale and page limit
`page_images_options.scale` (finite number > 0, default 2.0) SHALL set the rendering scale for both providers. `page_images_options.max_pages` (integer >= 1, default 1000) SHALL limit the stored pages, independently of `entity_extraction.max_pages`. `max_page_mb` (integer >= 1, default 32) and `max_document_mb` (integer >= 1, default 512) SHALL limit the image data of one page and of one document. All four SHALL be validated as strictly as `max_input_tokens`.

#### Scenario: More pages than the limit
- **WHEN** a document has 1,200 pages and `max_pages` is 1000
- **THEN** pages 1 to 1000 are stored and the omission is logged

#### Scenario: Invalid number
- **WHEN** any of the four options is 0, negative, a boolean or a string, `scale` is `NaN` or infinite, or one of the other three is a fraction
- **THEN** configuration validation fails and names the option

#### Scenario: Scale with Docling Serve
- **WHEN** `scale` is 1.5 and the provider is `docling_serve`
- **THEN** the request asks for `images_scale` 1.5

#### Scenario: Page limit above the document limit
- **WHEN** `max_page_mb` is greater than `max_document_mb`
- **THEN** configuration validation fails and names both options

### Requirement: Strict page image options
`page_images` and `page_images_options.allow_insecure_http` SHALL accept only booleans. `page_images_options.source` SHALL accept only its documented values. Unknown keys in `page_images_options` SHALL be rejected. Each error SHALL name the option.

#### Scenario: Boolean given as text
- **WHEN** `page_images` or `allow_insecure_http` is the string `"false"`
- **THEN** configuration validation fails and names the option

#### Scenario: Misspelled option
- **WHEN** `page_images_options` has the key `scal`
- **THEN** configuration validation fails and names the key

### Requirement: Page images require a conversion
With page images on, the operator SHALL convert the documents and SHALL NOT reuse existing content.

#### Scenario: Content column already present
- **WHEN** `page_images` is true and the input table already contains `doc_column`
- **THEN** the node fails with an error saying that page images must be enabled on the node that converts the documents

### Requirement: Page image storage
Page images SHALL be written through a storage port with a filesystem adapter as default. Other backends SHALL be registrable without changing the operator. The filesystem adapter SHALL write atomically and SHALL reject keys and prefixes that are empty, absolute, contain parent segments, or do not resolve to a path inside its base directory.

#### Scenario: Registered backend
- **WHEN** an external package registers a backend and `page_image_storage` selects it
- **THEN** images are written through it and no operator code changes

#### Scenario: Unsafe key
- **WHEN** a key contains `..` or starts with `/`
- **THEN** the write is rejected and no file is created

#### Scenario: Unsafe deletion
- **WHEN** the storage adapter is asked to delete a prefix that is empty, `/`, `.`, or contains `..`
- **THEN** the deletion is rejected and no file is removed

### Requirement: Page image deletion
The component that stores page images SHALL delete only prefixes of the form `results/<run>/<doc_uuid>/`. The storage port and its adapters SHALL NOT depend on this key layout.

#### Scenario: Deletion of more than one document
- **WHEN** the cleanup of page images is asked to delete `results/<run>/`
- **THEN** it raises an error and does not call the storage adapter

#### Scenario: Other user of the storage port
- **WHEN** another feature stores data under `reports/2026/` and deletes that prefix
- **THEN** the storage adapter deletes it, because the page image layout is not its concern

### Requirement: Page image storage selection
The backend SHALL be chosen by the `page_image_storage` block of the runtime configuration, then by `global_storage` when its type can store binary data, then the filesystem under the data path.

#### Scenario: Database as global storage
- **WHEN** `global_storage.type` is `postgres` and `page_image_storage` is absent
- **THEN** images are written to the filesystem, and one warning says so and that workers on other machines need shared storage

#### Scenario: Unknown backend
- **WHEN** `page_image_storage` names an unregistered type
- **THEN** the node fails before converting documents and lists the available types

### Requirement: Page image failures are per document
A failure to read, validate or store a page image SHALL fail only that document and SHALL trigger a best-effort deletion of the images already written for it. Stored data SHALL be verified to be PNG and within the configured size limits.

#### Scenario: Storage fails midway
- **WHEN** writing page 3 of 5 fails
- **THEN** the document is recorded as failed, pages 1 and 2 are deleted, and other documents complete

#### Scenario: Invalid image data
- **WHEN** a page image does not have a PNG signature
- **THEN** the document fails and nothing is stored under its prefix

### Requirement: Docling Serve page image sources
With `docling_serve`, `page_images_options.source` SHALL accept `auto` (default), `inline` and `bundle`. `inline` SHALL read images embedded in the Docling JSON, for inline and presigned results. `bundle` SHALL read them from the `resource_bundle` artifact. The operator SHALL NOT convert a document twice to find a working source.

#### Scenario: Bundle requested but not supported
- **WHEN** `source` is `bundle` and the server returns an inline result
- **THEN** the document fails with a message that suggests `source: inline`

#### Scenario: Presigned result without a bundle
- **WHEN** `source` is `bundle` and a document has no `resource_bundle` artifact
- **THEN** the document succeeds with an empty `image_path`

### Requirement: Automatic source selection
`auto` SHALL use `bundle` only when the server's capabilities report a presigned default target and allow `referenced` images, and SHALL otherwise use `inline`. The capabilities SHALL be read at most once per adapter instance.

#### Scenario: Server without artifact storage
- **WHEN** the server returns results inline and `source` is `auto`
- **THEN** images are read from the response and no artifact is downloaded

#### Scenario: Capabilities not available
- **WHEN** the capabilities request fails
- **THEN** `inline` is used and the run continues

#### Scenario: Server allows neither mode
- **WHEN** the capabilities allow neither `embedded` nor `referenced` images
- **THEN** the node fails before converting documents, and the message lists the allowed modes

### Requirement: Docling Serve options for page images
With page images on, the operator SHALL set the image export mode required by the source, overriding the user's value with a log line. It SHALL request page images without picture images unless the user set `include_images`.

#### Scenario: Image mode not allowed by the server
- **WHEN** the server rejects the image export mode with HTTP 422
- **THEN** the document fails with the server's reason and is not retried with another mode

#### Scenario: Markdown is unchanged
- **WHEN** the same document is processed with and without `page_images`, and `include_images` is not set
- **THEN** the content column is identical

### Requirement: Incomplete page image results
A result without page images SHALL give an empty `image_path`. A result that is corrupt or refers to an image it does not contain SHALL fail the document.

#### Scenario: JSON without pages
- **WHEN** the Docling JSON has no `pages` entry with an image
- **THEN** the document succeeds with an empty `image_path`, and a warning is logged if it is a PDF or image

#### Scenario: Corrupt archive
- **WHEN** the `resource_bundle` is not a readable zip or its JSON cannot be parsed
- **THEN** that document fails and the others complete

#### Scenario: Missing archive member
- **WHEN** the JSON names an image for page 4 that is not in the archive
- **THEN** the document fails and the images already stored for it are deleted

### Requirement: Safe artifact download
Artifact locations from Docling Serve SHALL be treated as untrusted. The operator SHALL download page image artifacts only over HTTPS, or HTTP when `page_images_options.allow_insecure_http` is true. It SHALL NOT follow redirects or send credentials, and SHALL enforce time and size limits while reading. Presigned URLs used for page images SHALL NOT appear in logs or error messages.

#### Scenario: Local file location
- **WHEN** an artifact location uses `file:`, a relative path or any scheme other than HTTPS
- **THEN** nothing is opened and the document fails with an "unsupported artifact location" error

#### Scenario: Download failure
- **WHEN** a presigned URL has expired
- **THEN** the document fails with an error that contains the HTTP status and not the URL

### Requirement: Allowed download hosts
For page images and text results, the operator SHALL NOT connect to a location whose host is, or resolves to, a link-local address or the instance metadata address `fd00:ec2::254`. Other private addresses SHALL stay allowed. Proxy and CA settings from the environment SHALL apply to these downloads.

#### Scenario: Link-local location
- **WHEN** an artifact location points to `169.254.169.254`, or to a name that resolves to it
- **THEN** no request is sent, and the document fails with an "unsupported artifact location" error

#### Scenario: Proxy with a netrc file
- **WHEN** `HTTPS_PROXY` is set and a netrc file has an entry for the storage host
- **THEN** the download goes through the proxy and carries no `Authorization` header

### Requirement: Download of text results
Downloads of Docling Serve text results SHALL enforce a time limit and a size limit of 512 MB while reading. Presigned URLs SHALL NOT appear in their logs or error messages. Only `https:` and `http:` locations SHALL be accepted; `http:` stays accepted so that existing deployments keep working. The operator SHALL NOT follow redirects, and SHALL NOT send credentials, including the API key of Docling Serve and credentials from the environment or a netrc file.

#### Scenario: Text result over the limit
- **WHEN** the primary text artifact is larger than the limit
- **THEN** reading stops at the limit and the document fails with an error that names the limit

#### Scenario: Text download fails
- **WHEN** the storage host answers with HTTP 403
- **THEN** the log line and the document's failure reason contain the status and not the URL

#### Scenario: Object store over HTTP
- **WHEN** a text artifact has an `http:` location
- **THEN** it is downloaded as before this change

#### Scenario: Text artifact with another scheme
- **WHEN** a text artifact has a `file:` or `ftp:` location, or a relative path
- **THEN** nothing is opened and the document fails with an "unsupported artifact location" error

#### Scenario: Text artifact that redirects
- **WHEN** the storage host answers with a redirect
- **THEN** the redirect is not followed, and the document fails with an error that contains the HTTP status and not the target

### Requirement: Safe reading of image data
Archives SHALL be read without extraction to disk, with limits on entry count, entry size and total size, and entries with unsafe names SHALL be rejected. Embedded images SHALL be accepted only as `data:image/png;base64` and size-checked before decoding.

#### Scenario: Unsafe archive entry
- **WHEN** the bundle's JSON refers to `../../etc/passwd`
- **THEN** the document fails and nothing outside the archive is read

#### Scenario: Oversized content
- **WHEN** a download or an uncompressed entry exceeds its limit
- **THEN** reading stops at the limit and the document fails

#### Scenario: Embedded image of another type
- **WHEN** a page image URI is `data:image/svg+xml` or an `https:` address
- **THEN** it is neither decoded nor fetched, and the document fails

### Requirement: Reusable extraction components
Layout parsing, chunking, merging, grounding and key-value conversion SHALL be usable from another Python package without running a flow, without a configured LLM provider and without importing Docling. The multi-chunk extractor SHALL accept the LLM call, prompt builder, token estimator and fatal-error check as arguments. Entity adapters that do not declare page-data support SHALL keep working without changes.

#### Scenario: Custom LLM client
- **WHEN** an external package passes its own function as the LLM call and supplies layout data
- **THEN** it receives the merged entity object and its grounding, can convert both to key-value records, without any `docpipe` LLM adapter being created

#### Scenario: Existing external adapter
- **WHEN** a registered entity adapter has the previous `extract_entities_single` signature
- **THEN** it is called without `pages_data` and its records have null boxes
