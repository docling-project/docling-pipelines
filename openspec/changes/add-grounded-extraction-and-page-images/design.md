# Design

This is the parent design for long-document extraction, entity grounding and page images. It defines the shared contracts, the behaviour changes, the documentation scope, the stages and the implementation detail. Requirements are in `specs/`; the work breakdown is in `tasks.md`.

## 1. Context

What `main` does today, checked in code:

| Area | Current behaviour |
|---|---|
| Input size | `LLMEntityAdapter.extract_entities_single` cuts content at `max_doc_chars` and logs a warning |
| Layout | Docling geometry is discarded. JSON is kept only when `additional_formats` lists `json`, in the fixed column `content_json` |
| Same-node flow | `_run_streaming_pipeline` submits each document to the entity stage as soon as its text is ready |
| Entity-only node | `text_extraction` is mandatory. With entity extraction on, documents are converted again even if the content column exists |
| Entity result | LLM providers write an object whose numbers are already text (`_normalise_response`). The `docling` provider writes a list of pages with `page_no`, `extracted_data` and `errors` |
| Curation | `SchemaProcessor.process_with_schema` accepts a dict only, so it cannot read the result of the `docling` provider |
| Page images | Not produced. The storage ports are text or record based |
| Docling Serve | Returns results inline, or as presigned artifact URLs when the server has artifact storage |

Pitfalls that the requirements rule out:

| Pitfall | Effect | Covered by |
|---|---|---|
| Reading table cells through `prov`. Docling `TableCell` has `bbox` and no `prov` | Tables cannot be grounded and disappear from paged prompts | Requirement "Layout data from Docling output" |
| Treating a document as a success when every chunk failed | Empty entities look like a valid result | "Chunk failure handling" |
| Keeping the `false` of the first chunk | A field described as "true if listed, else false" is `false` although a later chunk lists it | "Booleans across chunks" |
| Sending an unusable reply back to the model | The request can exceed `max_input_tokens`, and a cut-off reply is cut off again | "Repeated request after an unusable reply" |
| Stripping punctuation before matching | `1.75` matches `175`, and `-5` matches `5` | "Grounding match rules" |
| Containment without word boundaries | `5` is "found" in `2015`, `175` in `11750` | "Grounding match rules" |
| Writing nested cell values with Python `str` | Records hold `"{'rate': '5'}"` and `"True"` | "Key-value record content", "Values are text in key-value records" |
| Paging a document that fits one call | The prompt changes for documents that did not need it | "Token-budgeted entity extraction" |

## 2. Goals

1. No content is dropped silently.
2. Each extracted value can be traced to a page and a box, and to a page image when images are enabled.
3. The core is reusable as a package, with application-specific behaviour attached from outside.
4. A flow that does not use entity extraction or page images behaves as before, apart from the download rules (B14).

## 3. Architecture

```mermaid
graph TD
    subgraph Text stage
        DOC[Document] --> CONV[Text adapter: docling_library or docling_serve]
        CONV --> MD[Content column]
        CONV --> PARSE[docling_layout_parser]
        CONV --> IMG[Page image reader]
    end
    PARSE --> PD[PageData]
    IMG --> PERSIST[page_image_persister]
    PERSIST --> PORT[BinaryStoragePort]
    PERSIST --> IP[image_path column]
    subgraph Entity stage
        MD --> EXT[LayoutAwareEntityExtractor]
        PD --> EXT
        EXT --> GR[document_grounder]
        PD --> GR
        EXT --> KVP[kvp_entity_builder]
        GR --> KVP
        KVP --> ENT[entities column: key-value list]
    end
    ENT --> CUR[EntityCurationOperator]
```

The two halves share one conversion per document, one page numbering (Docling's 1-based `page_no`) and one place where the Docling request is assembled. They do not depend on each other: either can be used alone.

### 3.1 Layers

All paths are under `src/docpipe/`.

| Layer | Module | Responsibility |
|---|---|---|
| domain | `core/operators/extract/domain/page_models.py` | `PageSize`, `PageData`: page sizes and columnar word boxes. No Docling or framework import |
| ports | `extract/ports/outbound/text_extraction.py` | Adds `collect_page_data`. Shared `image_path` column handling |
| ports | `extract/ports/outbound/entity_extraction.py` | Adds `supports_page_data = False` and optional `pages_data` |
| ports | `storage/interfaces/binary_storage_port.py` | `BinaryStoragePort`: `put(*, key, data)`, `delete_prefix(*, prefix)`. Both check the key or prefix in the same way |
| services | `extract/services/docling_layout_parser.py` | Docling JSON to `PageData` |
| services | `extract/services/layout_sources.py` | Finds and parses the layout column of a row |
| services | `extract/services/page_data_store.py` | Take-once in-process hand-off |
| services | `extract/services/page_chunker.py`, `spatial_layout_builder.py` | Token-budgeted chunks from markdown or pages |
| services | `extract/services/layout_aware_entity_extractor.py` | Calls, merge, early stop, failure rules. Receives the LLM call as a function |
| services | `extract/services/document_grounder.py` | Values to boxes |
| services | `extract/services/kvp_entity_builder.py` | Key-value records and their inverse |
| services | `extract/services/page_image_keys.py`, `page_image_persister.py` | Key layout; validate, store, clean up |
| services | `extract/services/page_image_inline_reader.py`, `page_image_bundle_reader.py`, `artifact_fetcher.py` | Docling Serve image sources |
| adapters | `storage/file_system/binary_file_system_storage.py` | Default storage adapter |
| factories | `storage/binary_storage_factory.py` | Registry and configuration lookup |

Services depend on ports and domain types only. The operator wires them together.

### 3.2 Contracts

**`PageData`** holds page sizes, one joined text buffer, word offsets, a flat float array of boxes and per-page word ranges. It is picklable, because text workers may be processes. It never holds images.

**Coordinates** are PDF points with a top-left origin. A consumer draws a box on a page image with `pixel = point * page_images_options.scale`, because the image is rendered at that many pixels per point. The overlay test in Stage 5 checks this for both a PDF and an image input.

**Internal result.** `extract_entities_single` returns the extracted object as `entities` and the locations as a sibling `grounding`. The operator and `EntityExtractionService` turn both into key-value records when they write the column. LLM adapters therefore need no change to produce the new format, and a package consumer can still use the plain object. The `docling` adapter merges its pages into one object and reports the page of each value in `grounding`, with a null box.

**`entities` column.** A JSON string holding a list of records. This is one table cell:

```json
{
  "id": "KVP_000009",
  "type": "only_value",
  "key": { "id": "KEY_000009", "raw_text": null, "normalized_text": null, "bbox": null, "semantic_label": "line_items.amount" },
  "value": {
    "id": "VALUE_000009", "raw_text": "175", "normalized_text": "175",
    "bbox": { "x": 388.81, "y": 306.09, "width": 14.03, "height": 7.0, "page_number": 1 }
  },
  "page_number": 1, "confidence": 1.0, "status": "found",
  "group_id": "KVP_GROUP_line_items_000000", "table_id": "KVP_TABLE_line_items", "table_name": "line_items",
  "table_row_index": 0, "table_col_index": 0
}
```

The last five fields appear only on table cells. A plain field has the same structure without them:

```json
{
  "id": "KVP_000001",
  "type": "only_value",
  "key": { "id": "KEY_000001", "raw_text": null, "normalized_text": null, "bbox": null, "semantic_label": "vendor.address.city" },
  "value": {
    "id": "VALUE_000001", "raw_text": "Pune", "normalized_text": "Pune",
    "bbox": { "x": 72.0, "y": 118.4, "width": 24.6, "height": 9.0, "page_number": 1 }
  },
  "page_number": 1, "confidence": 1.0, "status": "found"
}
```

| Case | Record |
|---|---|
| Plain field | Label is the field name |
| Nested object | Label is the dotted path, for example `vendor.address.city` |
| List of objects | One record per cell, label `<list>.<column>`, with row and column indexes |
| List of plain values | One record per item, label `<list>[<index>]` |
| Value not located, or no layout | `bbox` and `page_number` null, `confidence` 0.0, `status` `not_found` |
| Value from the `docling` provider | Same, but `page_number` is the page the value came from |
| List of objects in a nested object | A table named by its dotted path: `table_name` `vendor.contacts`, label `vendor.contacts.email` |
| List inside a table cell | Belongs to the cell's row. Label with an index: `line_items.codes[0]`, or `line_items.taxes[0].rate` for objects |
| List that mixes objects and plain values | Not a table. One record per value: `<list>[<index>]` or `<list>[<index>].<field>` |
| Null, empty (`""`), blank or missing table cell | Record with null value text, never `""`, and `status` `not_found` |
| Null, empty or blank field outside a table, or empty list | No record |
| Number or boolean | Text in JSON spelling: `"5"`, `"true"` |

**Without layout.** When only markdown is available, the same record keeps its value and has no position:

```json
{
  "id": "KVP_000001",
  "type": "only_value",
  "key": { "id": "KEY_000001", "raw_text": null, "normalized_text": null, "bbox": null, "semantic_label": "invoice_number" },
  "value": { "id": "VALUE_000001", "raw_text": "INV-102", "normalized_text": "INV-102", "bbox": null },
  "page_number": null, "confidence": 0.0, "status": "not_found"
}
```

| Situation | Layout available? |
|---|---|
| Text and entities in one Extract node, PDF or image, any output format | Yes. The node collects layout itself, even when the content column is markdown, and also after a classifier node (D15) |
| Entity-only node, upstream node listed `json` in `additional_formats` | Yes |
| Entity-only node, upstream node wrote only markdown | No |
| Formats without page positions, for example Markdown and plain text | No |
| One table item with locations on several pages | Not for the cells of that table (12.1) |

**Table columns** are all fields that occur in any row, in the order in which they first occur. `table_col_index` is the position in that order. A row whose list in a cell is shorter than in other rows has no record for the missing items. The inverse function rebuilds the object from the labels and indexes. Field names that contain a dot or a bracket cannot be told apart from nesting, so they come back as nested objects.

Ids are numbered in document order, from 1, and are unique within a document.

**Image keys:** `results/{job_run_id}/{doc_uuid}/page_images/{page_no}.png`, relative to the storage root. `image_path` is the glob `results/{job_run_id}/{doc_uuid}/page_images/*.png`, or `""`. `doc_uuid` is generated per attempt. When there is no job run (direct library use), `adhoc-<uuid>` takes the place of `job_run_id`. A `job_run_id` that is not a safe path segment is rejected.

### 3.3 Configuration

```yaml
text_extraction:
  provider: docling_serve
  page_images: false            # opt-in
  page_images_options:          # optional, read only when page_images is true
    scale: 2.0                  # both providers
    max_pages: 1000
    source: auto                # docling_serve only: auto | inline | bundle
    allow_insecure_http: false  # docling_serve only
    max_page_mb: 32
    max_document_mb: 512
entity_extraction:
  provider: litellm
  max_input_tokens: 4096        # integer >= 1
  max_pages: 1000               # integer >= 1
```

`source` arrives with Stage 6 and `allow_insecure_http` with Stage 7. The size limits are proposals, to be confirmed in Stage 6 against real documents. Storage is chosen in `docling-pipelines-config.yaml` through `page_image_storage`, not in the flow.

## 4. Reuse and extension points

`docpipe` is used in two ways: by running flows, and as a Python package inside another application. The core must work on its own, and an application must be able to reuse and extend it without forking it.

| Concern | In `docpipe` | Extension point for an application |
|---|---|---|
| Layout parsing, chunking, merging, grounding | Yes, as plain functions and classes | Nothing |
| LLM call | `LLMInferencePort` adapters | Any function passed to `LayoutAwareEntityExtractor(llm_call=...)`, or an `EntityExtractionPort` adapter |
| Which errors stop a document | Default: retryable per chunk | `is_fatal_error` callback |
| Token counting | Characters / 4 | `estimate_tokens` callback |
| Prompt and schema source | Document classes and `custom_schema` | `build_prompt` callback; schema passed per call |
| Entity output | Key-value records | Reads the records, or builds its own shape from the `entities` and `grounding` results |
| Page image storage | Port, registry, filesystem adapter | A class registered with `@register_binary_storage` |
| Text extraction | Two Docling adapters | May run its own and reuse only `parse_docling_json` and `PageDataStore` |
| Usage statistics, multi-tenancy, permissions, retention | Not present | Application code |

Rules:

1. Dependencies point one way: an application imports `docpipe`, never the reverse. Nothing specific to one application (names, imports, configuration keys) belongs in this repository.
2. The supported import surface is `extract/domain/page_models.py`, the public functions and classes of the services in 3.1, the two extraction ports, `BinaryStoragePort` and its registry. A test imports each of them. Changes follow `docs/guides/DEPRECATION_POLICY.md`.
3. The services import no Docling package at module level, so the slim distribution can use them.

What was deliberately left out: a choice of entity formats or a formatter registry (one format and access to the extracted object are enough), placeholder entries for unsupported layout formats, and read or list methods on the storage port (nothing in this repository reads the images yet).

## 5. Decisions

**D1. `entities` is always a key-value list. [breaking]**
The list is written in every case and for every provider, so a consumer handles one shape and the shape never varies between rows. No setting restores the object, and curation reads only the list. Boxes are inside the records, so there is no separate grounding column. Consequences, all documented as breaking: values are text, and empty fields outside tables have no record.
*Alternatives:* keep the object and make the list optional (two formats to maintain and to test); list only when grounded (consumers would have to handle both shapes).

**D2. Page only when needed.** A document that fits one call uses the same markdown prompt as without a limit. A document over the budget, or over `max_pages`, uses the layout text.

**D3. `max_input_tokens` covers the whole prompt; `max_doc_chars` is a deprecated alias for the content size.**
The prompt overhead is measured by building the real prompt with empty content, not assumed constant. `max_doc_chars` maps to a content budget of `ceil(chars / 4)` tokens. If it covered the whole prompt instead, a document that fits today would be split after the upgrade. `max_input_tokens` wins if both are set. Following `docs/guides/DEPRECATION_POLICY.md`, the alias stays for at least two minor releases and is removed in the next major release after that. From then on, setting it is an error.

**D4. An oversized page is split on line boundaries.**
The alternatives are to send it whole or to raise the budget. Splitting is the only option that keeps the budget a real limit, which matters for spreadsheets, where one sheet is one page. Parts keep the page number.

**D5. First non-empty value wins; lists are concatenated.** Document headers usually carry the correct value, and later pages often repeat it in shortened form. The exception is a boolean: a later `true` replaces a `false`. #1058 sends field descriptions to the model, and recommends "else false" for a missing entry. Each chunk then answers `false` unless it mentions the topic itself. The cost is that a schema with a boolean that stays `false` is read to the end.

**D6. Grounding matches numbers as numbers and text on word boundaries.** Scores stay 1.0 (equal) and 0.85 (contained), with a 0.70 threshold. Containment needs at least four alphanumeric characters. #1058 asks the model for plain numbers, `YYYY-MM-DD` and `true` or `false`, so these values can differ from the printed text. Currency and percent signs are ignored, and dates are compared as dates. A date such as `03/04/2024` can mean two days and is not matched. A boolean has no text to point to. A wrong box shown as certain is worse than `not_found`.

**D7. Layout column.** The parser reads `content_json`, the column the Extract operator writes, then `<doc_column>_json` for tables from other producers.

**D8. Entity-only nodes reuse existing content.** Without this, a flow with separate text and entity nodes converts every document twice. It applies only to adapters with `supports_page_data`; the binary-based `docling` entity adapter is unaffected.

**D9. Page images are fetched inline first, with the bundle as an optimisation.**
Trying the bundle first would convert a document twice whenever the guess is wrong. Embedded images in the JSON work whether the server returns results inline or as presigned artifacts, so `inline` is the safe default and ships first. `auto` picks `bundle` only when `GET /v1/capabilities` says the server uses presigned targets and allows `referenced`. If the probe fails, `inline` is used and no document is converted twice. If the server allows neither mode, the node fails before converting anything.

**D10. One generic binary storage port.** Storing bytes under a key is not specific to images or to extraction, so the port sits with the other storage ports and image rules stay in the persister. This includes deletion: the storage adapter checks only that a path is safe, and the persister checks that a prefix belongs to one document.

**D11. `global_storage` is used only if it can store bytes.** Deployments often set it to `postgres` or `duckdb`. In that case page images fall back to the filesystem with one warning, because workers on other machines then need shared storage. An unknown type in `page_image_storage` itself is an error.

**D12. Images never enter the table.** With page images on, Docling's JSON export contains every page as base64 (confirmed with docling-core 2.108.0). The operator removes `pages.*.image` before writing `content_json` or parsing layout.

**D13. `page_images` and existing content.** Images need a conversion. If the content column already exists in the input, the node fails with a configuration error instead of writing empty paths.

**D14. Page limits are independent.** `entity_extraction.max_pages` limits what the LLM reads. `page_images_options.max_pages` limits what is stored. Sharing one value would make a cost setting for one feature truncate the other.

**D15. The classifier no longer passes its text to Extract.**
Done in #1030. Before it, `DocumentClassifierOperator` added the text it extracted as temporary columns, and an Extract node with `docling_library` and no `provider_config` used that text instead of converting the document. This text is markdown without layout, so a flow of classifier and Extract would have got no boxes, although the same Extract node alone would. Both the columns and the check in Extract are removed. Extract now behaves the same after any node, and `page_images` needs no special case. The cost is a second conversion in such flows, about one second per page in a local measurement of short PDFs without OCR.
*Alternatives:* skip the reuse only when layout is needed (the shortcut stays for text-only nodes, but the result still depends on the node before); let the classifier collect layout too (large data in the table, or a hand-off between nodes that does not work with distributed workers).

## 6. Behaviour Changes

### 6.1 Summary

| # | Area | Today | New | Who is affected |
|---|---|---|---|---|
| B1 | Long documents | Cut at 8,000 characters | Split into several calls and merged | Every LLM entity flow with long documents: complete results, more LLM calls |
| B2 | Default size | 8,000 characters of content | 4,096 tokens (about 16,000 characters) for the whole prompt | Every LLM entity flow. Models with a context window under 4,096 tokens plus output need a lower value |
| B3 | `max_doc_chars` | Truncation limit | Deprecated. Content size per call | Flows that set it: one warning per run, no more truncation |
| B4 | `entities` column | Object from LLM providers, list of pages from `docling` | **Breaking:** list of key-value records with page and box | Every consumer of the column, for all entity providers |
| B5 | Serve request | `json` only if listed | `json` also requested when the same node grounds entities | Larger responses from Docling Serve. `content_json` still appears only if listed |
| B6 | `pages_processed` | Estimated for Serve results without JSON, and always for artifact results | Native page count whenever layout was collected (accepted) | Page statistics can change for same-node LLM flows on Docling Serve |
| B7 | Entity-only node | Converts the document again | Uses the existing content column | Flows with two Extract nodes: faster, and the first node's text is kept |
| B8 | All chunks fail | Not applicable | Document recorded as failed | Paged documents |
| B9 | Some chunks fail | Not applicable | Document succeeds with the rest, is counted in node metadata and logged | Paged documents, and the `docling` provider when pages have errors |
| B10 | Values in `entities` | Text, except booleans, and numbers from the `docling` provider | **Breaking:** always text | Consumers that read booleans, or numbers from the `docling` provider |
| B11 | Curation | Object input | **Breaking:** list input only. A boolean copied without a transformation becomes the text `true` or `false` in `transformed_entities`. Results of the `docling` provider can now be curated. | Consumers of booleans in `transformed_entities`, including `entity_store`, which derives column types from the values |
| B12 | Page images | None | Files and `image_path` with `page_images: true` | Opt-in only |
| B13 | `image_export_mode` | Schema rejects `referenced`; README allows `referenced` and `none` | `referenced` accepted; README lists the three real values. Overridden, with a log line, when page images are on | Docling Serve flows |
| B14 | Download of Docling Serve text results | Before #1068: redirects were followed and netrc credentials were sent. No size limit | Merged with #1068: no redirects, no credentials, no link-local addresses. Stage 7: limit of 512 MB, only `https:` and `http:` locations, and failure messages give the HTTP status only | Docling Serve flows with artifact storage, if the storage host redirects, has a link-local address or needs credentials beyond the presigned URL, or if a text result is larger than the limit |
| B15 | Classifier followed by Extract (#1030, merged) | Extract took over the markdown of the classifier when it used `docling_library` without `provider_config` | Extract converts the documents itself. The columns `_temp_content_for_extract` and `_temp_pages_processed` are gone | Such flows: one more conversion per document, and the native page count in `pages_processed` |
| B16 | Unusable reply of the model | Document succeeds without entities | One more request, then the document or the part fails | LLM entity flows: some documents that looked successful are now in `failed_docs` |

Unchanged: text-only flows that use the Docling library, how the `docling` entity provider reads documents, the columns of `expand_extracted_data` for LLM providers, REST routes and DTOs, the CLI, and the Python API signatures.

### 6.2 Examples

**The `entities` column.** Before:

```json
{ "invoice_number": "INV-102", "total_amount": "4310.0", "line_items": [ { "description": "Cement", "amount": "175" } ] }
```

After (`id`, `key` and `type` details shortened; the full record is in 3.2):

```json
[
  { "key": { "semantic_label": "invoice_number" }, "value": { "raw_text": "INV-102", "bbox": { "x": 375.78, "y": 68.02, "width": 53.11, "height": 6.0, "page_number": 1 } }, "page_number": 1, "confidence": 1.0, "status": "found" },
  { "key": { "semantic_label": "total_amount" }, "value": { "raw_text": "4310.0", "bbox": { "x": 410.2, "y": 512.4, "width": 38.9, "height": 7.0, "page_number": 28 } }, "page_number": 28, "confidence": 1.0, "status": "found" },
  { "key": { "semantic_label": "line_items.description" }, "value": { "raw_text": "Cement", "bbox": null }, "page_number": null, "confidence": 0.0, "status": "not_found", "table_name": "line_items", "table_row_index": 0, "table_col_index": 0 },
  { "key": { "semantic_label": "line_items.amount" }, "value": { "raw_text": "175", "bbox": { "x": 388.81, "y": 306.09, "width": 14.03, "height": 7.0, "page_number": 1 } }, "page_number": 1, "confidence": 1.0, "status": "found", "table_name": "line_items", "table_row_index": 0, "table_col_index": 1 }
]
```

The `docling` provider wrote a list of pages before: `[{ "page_no": 1, "extracted_data": { ... }, "errors": [] }]`. It now writes the same records as above, with null boxes.

To get the object back in Python: `kvp_entities_to_dict(kvps=json.loads(row["entities"]))`. Values stay text.

**A long invoice.** A 30-page PDF has its total on page 28. Today `total_amount` is `null`. After Stage 1 it is extracted, and after Stage 3 its record carries page 28 and the box.

**The size limit.** Before: `"max_doc_chars": 8000`. After: `"max_input_tokens": 4096`, or omit it, because 4096 is the default. The old name keeps working during the deprecation window. A rough conversion is `max_doc_chars / 4` plus the size of the prompt and schema.

**Split nodes.** `text_extraction` stays mandatory on the second node:

```json
{
  "flow_name": "split-node-grounding",
  "flow": [
    { "type": "ingest_source", "name": "ingest", "config": { "provider": "filesystem", "connection_params": { "paths": ["./docs"] } } },
    { "type": "extract_operator", "name": "text", "depends_on": ["ingest"],
      "config": { "text_extraction": { "provider": "docling_library", "provider_config": { "additional_formats": ["json"] } } } },
    { "type": "extract_operator", "name": "entities", "depends_on": ["text"],
      "config": { "text_extraction": { "provider": "docling_library" },
                  "entity_extraction": { "provider": "litellm", "provider_config": { "model_id": "openai/granite4" },
                                         "custom_schema": { "invoice_number": "string" } } } }
  ]
}
```

Without `additional_formats: ["json"]` the second node still extracts entities, logs one warning, and writes records with null boxes.

### 6.3 Effect on flows and package users

| Scenario | Running a flow | Using `docpipe` as a package |
|---|---|---|
| Default | `entities` list of records | Same through `ExtractOperator` and `EntityExtractionService`. Direct callers of an adapter receive the object and `grounding`, and can call `build_kvp_entities` |
| Custom adapter without `pages_data` | Works: the argument is passed only to adapters with `supports_page_data` | Same |
| Image storage | Files under `DOCPIPE_DATA_PATH` | Registered backend selected in `page_image_storage` |

### 6.4 Compatibility and migration

The entity format is breaking (B4, B10, B11). These consumers must act:

| Consumer | Action | When |
|---|---|---|
| Flows that set `max_doc_chars` | Replace with `max_input_tokens`, or remove it | Within the deprecation window |
| Anyone who curates tables written before the upgrade, or by another tool | Extract again, or convert each object with `build_kvp_entities(extracted=..., grounding={})` | Before curating |
| Code, SQL or dashboards that read fields from `entities` | Look up records by `key.semantic_label`, convert with `kvp_entities_to_dict`, or use `expand_extracted_data` | Before upgrading |
| Custom operators downstream of Extract | Same | Before upgrading |
| `entity_store` with `entities_column` set to the Extract output | It accepts only an object. Put `entity_curation` before it, which is the default setup | Before upgrading |
| `entity_store` tables with boolean columns | Curation has no boolean transformation, so these values are now the text `true` or `false`. New tables get a text column. Compare with the text, or cast it in the query | Before upgrading |
| Readers of `page_no` or `errors` from the `docling` provider | Use `page_number` of each record. Failed pages are in the log, and a document with no usable page is in `failed_docs` | Before upgrading |
| Models with a small context window | Set `max_input_tokens` so that input plus `max_tokens` fits | Before upgrading |
| Anyone tracking LLM cost | Expect more calls for long documents. `max_pages` bounds them | After upgrading |

**Rollback.** Each stage can be reverted on its own from the top of the stack. No stored data is migrated. After a rollback of Stage 2, the older curation operator cannot read lists written in between, so those documents must be extracted again. A flow saved with new keys still loads on an older version, because unknown keys are ignored, but truncation returns.

### 6.5 Text for the "Breaking Changes" section of each PR

**Spec PR**

> - **Planned breaking change (Stage 2):** `entities` becomes a JSON list of key-value records for all entity providers, and `EntityCurationOperator` accepts only that list. There is no compatibility setting.
> - **Release:** all stages ship together in v3.0.0, because `RELEASE_PROCESS.md` ties breaking changes to a major release. Stage 2 includes the migration guide.
> - `max_doc_chars` is deprecated, not removed. It follows the normal deprecation window.

**Stage 1**: no breaking change of an interface. Under "Description":

> - `entity_extraction.max_doc_chars` is deprecated. Use `max_input_tokens` (default 4096), which covers the whole prompt. The old name works for at least two more minor releases.
> - Long documents are split into several LLM calls instead of being cut, so the number of calls can rise.
> - A reply without the requested JSON object is asked for once more. If that fails too, the document is recorded as failed. Before, it succeeded without entities.

**Stage 2**

> - **This PR contains the breaking change announced in the spec PR (link). It ships in v3.0.0.**
> - The `entities` column is now a JSON list of key-value records instead of an object (LLM providers) or a list of pages (`docling` provider). See the structure and examples in the migration guide.
> - Values in the records are always text, including booleans. Empty fields outside tables have no record.
> - In `transformed_entities`, booleans that a document class copies without a transformation are now text.
> - A document whose pages all fail with the `docling` provider is now recorded as failed. Before, it succeeded and the errors were only in the column.
> - `EntityCurationOperator` accepts only the new format. Tables that hold the old object must be extracted again or converted.
> - `expand_extracted_data` columns are unchanged.

Other stages: "None". The Stage 3 description should mention the `pages_processed` change (B6) and content reuse (B7), the Stage 4 description `max_pages`, and the Stage 7 description the download limit (B14).

Commits for Stage 2 carry a `BREAKING CHANGE:` footer, as `CONTRIBUTING.md` asks. The breaking change is the first item of the release notes, with a link to the migration guide.

### 6.6 Regression risks

| Risk | Guard |
|---|---|
| The prompt changes for documents that fit one call | Test that compares the message sent before and after |
| A reader of the old object format is missed | Search for readers of the column in `src`, `examples`, `sample_flows`, notebooks and tests in Stage 2; curation integration test |
| Rows and new columns get out of step when documents fail | Mixed-success tests on both table assembly paths |
| Memory grows with long documents | Benchmark in Stage 3, limit in section 9 |
| Text-only flows start requesting JSON | Test on the exact Docling Serve request |

## 7. Documentation Updates

Documentation ships in the same PR as the behaviour it describes.

| Document | Change | Stage |
|---|---|---|
| `docs/operators/extract/extract_operator_readme.md` | Paging, `max_input_tokens`, `max_doc_chars` deprecation notice | 1 |
| | Key-value format of `entities`, reading it, converting it back | 2 |
| | Boxes and page numbers, coordinates, split-node setup, troubleshooting for missing boxes | 3 |
| | `max_pages` | 4 |
| | `page_images`, key layout, `image_path`, drawing a box on an image | 5 |
| | Docling Serve image sources; correct `image_export_mode` values | 6 |
| | Bundle source and security limits | 7 |
| `docs/reference/OPERATORS.md` | Parameters and output columns of each stage | 1 to 7 |
| `docs/guides/UNIFIED_LLM_ARCHITECTURE_GUIDE.md` | Replace `max_doc_chars` in examples | 1 |
| `docs/guides/UI_USER_GUIDE.md` | Extract panel fields | 8 |
| `docs/internals/NODE_METADATA_AGGREGATION_STRATEGY.md` | New summed counters | 1, 4 |
| `docs/guides/FLOW_CONFIGURATION_GUIDE.md` | Same-node and split-node grounding | 3 |
| `ARCHITECTURE.md` | Extract section: layout hand-off and services | 3 |
| | Binary storage port | 5 |
| `docs/operators/functional/entity_curation_readme.md` | List input only, text values, `raw_kvp` example | 2 |
| `docs/operators/quality/document_classifier_readme.md` | Remove the content reuse section and columns | Preparation (0.3), done in #1030 |
| `docs/guides/EXTERNAL_OPERATOR_INTEGRATION.md` | New section "Reusing grounded extraction": import surface, callbacks, boundary table | 3 |
| | Registering a storage backend | 5 |
| `docs/guides/ADVANCED_CONFIGURATION.md` | `page_image_storage`, fallback rules, shared storage for distributed workers | 5 |
| `docs/guides/SECURITY_BEST_PRACTICES.md` | Page images hold unredacted content and outlive the job run | 5 |
| | Artifact download rules | 7 |
| **New:** `docs/guides/MIGRATION_GUIDE_v3_0.md` | From the template: sections 6.1, 6.2 and 6.4, with before and after examples for the entity format and the size limit. Curation's format error links to it. For Stage 2 it includes a DuckDB query that reads a field from the records, because a JSON path query on the old object returns null without an error | Started in 1, extended by each stage |
| **New:** `docs/guides/GROUNDED_EXTRACTION_GUIDE.md` | End-to-end: extract, ground, save pages, draw the box | 3, completed in 5 |

Samples and examples:

| File | Change | Stage |
|---|---|---|
| `sample_flows/operators/entity_extraction_{litellm,watsonx}.json`, `entity_curation_ollama.json`, `sample_flows/quickstart/complete_pipeline_watsonx.json` | `max_doc_chars` to `max_input_tokens` | 1 |
| `examples/extract_operator_example.py`, `examples/notebooks/03_document_extraction.ipynb`, `tests/integration/operators/extract/README.md` | Same | 1 |
| `examples/extract_operator_example.py`, `examples/entity_curation_example.py`, `examples/notebooks/03_document_extraction.ipynb` | Print and build `entities` as records | 2 |
| **New:** `sample_flows/operators/grounded_extraction_split_node.json` | The flow in 6.2 | 3 |
| **New:** `sample_flows/operators/page_images_docling_library.json`, `page_images_docling_serve.json` | One per provider | 5, 6 |
| `docling-pipelines-config.yaml`, its `.example`, and both copies under `deployments/docker/` | Commented `page_image_storage` block | 5 |

`CHANGELOG.md` is updated by maintainers at release time.

## 8. Implementation Stages

Each stage is one PR. All stages ship together in v3.0.0.

```mermaid
graph LR
    P0[PR 0 Spec] --> S1[1 Long documents]
    S1 --> S2[2 Key-value output]
    S2 --> S3
    R[Classifier reuse removed] --> S3
    R --> S5
    S3 --> S4[4 Page-aware paging]
    P0 --> S5[5 Page images: library]
    S5 --> S6[6 Page images: Serve]
    S6 --> S7[7 Bundle source]
    S4 --> S8[8 UI]
    S7 --> S8
```

| Stage | Value delivered | Depends on | Done when |
|---|---|---|---|
| **1. Long documents** | No silent loss, with any provider | Spec approved | A value beyond 8,000 characters is extracted; documents that fit are sent whole in one call; `max_doc_chars` still works with a warning |
| **2. Key-value output (breaking)** | One entity format for every flow, with curation reading it | 1 (merge rules and counter) | `entities` is a list for all providers, with null boxes; curation reads the list and gives the expected tables |
| **3. Grounding** | Page and box in each record, same-node and split-node | 1, 2, task 0.3 | Boxes for scalars and table cells match fixtures; benchmark met |
| **4. Page-aware paging** | Table layout kept in long documents; `max_pages` | 3 | Paged prompts contain table rows; page limit honoured |
| **5. Page images, library** | Page PNGs and pluggable storage | Spec approved, task 0.3 | N pages give N files; a grounded box lands on its text in the image |
| **6. Page images, Serve** | Same for remote conversion, on any server setup | 5 | Works inline and with presigned artifacts on a live server |
| **7. Bundle source and safe downloads** | Lower memory for large documents; all downloads bounded | 6 | A large document is stored without holding all images in memory; text downloads use the same helper |
| **8. UI** | Extract panel edits the new settings | 1, 4, 5 (merged last) | Limits and the page image switch can be edited; editing the limit of an old node replaces `max_doc_chars` |

**Stacking.** There are two backend tracks, 1 to 4 and 5 to 7, and Stage 8 for the UI at the end. Both edit `extract_operator.py`, `text_extraction.py` and the text adapters, so running them in parallel costs rebases. The recommended merge order is 1 to 8. If page images are more urgent, 5 can go first. The overlay test needs both 3 and 5 and belongs to whichever merges second.

**UI last.** Until Stage 8 is merged, the panel shows the old size field. It keeps working through the deprecated alias, so the other stages do not depend on Stage 8.

**Why not fewer or more.** Stage 2 comes before grounding so that the format of `entities` breaks once; Stage 3 then only fills in boxes. Stages 3 and 4 could be one PR, but grounding is reviewable without prompt changes. Models, parser and store are not separate PRs because they do nothing visible alone.

## 9. Verification

- **Unit:** each service; both table assembly paths; configuration validation; import surface.
- **Fixtures:** small Docling JSON files generated by the pinned Docling version, including a table, a multi-page table and both coordinate origins. A table item with two `prov` entries is made by editing one of them, if Docling does not produce it. Hand-written JSON can hide structural differences, such as cells without `prov`.
- **Integration:** same-node and split-node flows with a fake LLM; live Docling Serve with artifact storage on and off for Stages 6 and 7.
- **Benchmark (Stage 3):** 300 pages of 500 words and 200 fields. Proposed limits: grounding under 5 seconds, peak memory no more than 20% above the same flow without grounding. A linear scan took 0.08 seconds per unmatched field at 20 pages in an early measurement, so an index over normalised words is needed.
- **Gate for Stage 6:** embedded page images on both delivery modes were confirmed by reading server code, not by a live run. Confirm that before writing the adapter.

## 10. Risks and Limitations

| Risk | Mitigation |
|---|---|
| More LLM calls raise cost and time | `max_pages`, `max_input_tokens`, early stop, counters in node metadata |
| Repeated values: a value such as `5` may occur many times, and the first match is reported | Page hints narrow the search; documented as a limitation |
| Word boxes are interpolated inside a paragraph box, so a value in a multi-line paragraph gets the full paragraph height | Documented. Table cells and single-line text are precise |
| A table reported as one item over several pages has cells without a page | They get no box, because a wrong page is worse than none. The standard PDF pipeline of docling 2.150.1 reports one item per page |
| A table row split across chunks may come back as two rows | Text is split between lines where possible, and the header of a split table is repeated. Data rows are not repeated as context, because models extract them again. No stitching for specific document types |
| Page images contain content that redaction operators removed from text | Off by default; documented in the security guide |
| Inline images enlarge the response by about a third, and the whole response is in memory while it is parsed | Size limits in Stage 6. The guide recommends the bundle source of Stage 7 for long documents |
| Images remain after a run is deleted or a worker is killed | Documented. A retention tool is a follow-up |
| Distributed workers write to local disks | Shared storage required, as for the existing table outputs |

## 11. Decisions and Open Questions

Decided on 2026-12-21:

| Topic | Decision |
|---|---|
| Entity format | Key-value list only, without backward compatibility, for the Extract output and the curation input. Listed as breaking (D1) |
| `max_doc_chars` | Replaced by `max_input_tokens`, default 4096. Kept as a deprecated alias for at least two minor releases, then removed (D3) |
| Oversized page | Split on line boundaries (D4) |
| `pages_processed` | Native page count accepted (B6) |
| Documents without layout | Status stays `not_found`, with one warning per run. No separate status |
| UI | All UI work is one last stage, including a switch for `page_images` |
| Limits for downloads of Docling Serve text results | Included in Stage 7 (B14) |

Decided on 2026-12-23, after review:

| Topic | Decision |
|---|---|
| Text passed from the classifier to Extract | Removed (D15), merged with #1030 |

Decided on 2026-12-29, after review:

| Topic | Decision |
|---|---|
| Version of the release | v3.0.0 for all stages, because the entity format is a breaking change |
| Downloads from Docling Serve locations | No credentials, no redirects and no link-local addresses (12.7), merged with #1068 |

Decided on 2026-12-31:

| Topic | Decision |
|---|---|
| Unusable replies, field formats | Follow #1058, also for documents in several calls (D5, D6, 12.2) |

## 12. Implementation Reference

Technical detail that the stages rely on. Facts about Docling come from docling 2.150.1, docling-core 2.108.0 and docling-jobkit 3.9.1.

### 12.1 Layout data (Stage 3)

```python
@dataclass(frozen=True, slots=True)
class PageSize:
    width: float
    height: float

@dataclass(slots=True)
class PageData:
    pages: dict[int, PageSize]                     # 1-based page number to size in points
    text_blob: str                                 # all words, separated by spaces
    word_offsets: list[tuple[int, int]]            # start and end of each word in text_blob
    word_boxes: array                              # array("f"): x0, y0, x1, y1 per word
    page_word_indices: dict[int, tuple[int, int]]  # page number to word index range
```

- **Why columnar:** 16 bytes per box instead of about 200 for a dictionary. Raw Docling JSON can be tens of megabytes per document, so it is parsed at once and dropped.
- **Items parsed:** paragraphs, headings, lists, code, captions, and table cells (`table.data.table_cells`).
- **Page of a table cell:** a cell has a `bbox` but no page number, so its page is the page of the table's `prov`. The standard PDF pipeline creates one `TableItem` with one `prov` for each page. The format also allows a `TableItem` with several `prov` entries. If these name more than one page, skip the cells, as docling-core does in its own check of page bounds.
- **Coordinates:** for a `BOTTOMLEFT` origin, `y0 = page_height - t` and `y1 = page_height - b`. The box is then normalised to `(min(l, r), min(y0, y1), max(l, r), max(y0, y1))`.
- **`PageDataStore`:** thread-safe. `take(doc_id)` returns and removes the entry. It is a context manager that clears itself on exit. Finished text and entity futures are removed from the lookup tables as results arrive.
- **No layout for text files:** `.txt` files get a generated document without positions. Do not export or parse JSON for them.
- **DocLang content:** with `doc_format: doclang`, the content column holds XML. It is sent to the LLM as it is today. Grounding uses the layout and does not depend on the content format.
- **Content reuse in entity-only nodes:** decide before file extensions are checked, because the content no longer has to be converted. Use `EntityExtractionService`, not the streaming path, and pass each row's layout to the adapter there.
- **Artifact results of Docling Serve:** return the page count from the parsed layout. Today only inline results do.
- **Layout lookup:** one mapping from format to parser, with `json` as its only entry.

### 12.2 Chunks and calls (Stages 1 and 4)

```python
@dataclass(frozen=True, slots=True)
class PageChunk:
    page_numbers: list[int]   # empty when the chunk comes from markdown
    content: str
    token_count: int
```

- **Result of the extractor:** `entities`, `grounding`, number of pages sent, number of LLM calls, whether `max_pages` cut the document, and page hints by field path.
- **Token estimate:** `ceil(characters / 4)`. The content budget is `max_input_tokens` minus the measured prompt overhead and the reserve for a repeated table header, and at least 256. The overhead includes the note of a repeated request. Field descriptions and formats (#1058) are part of the prompt, so they are counted too.
- **Early stop:** decided from the JSON template that the prompt shows, plus the values returned so far. The template shows every nested field of the `fields` format as a list, so schemas with nested fields always process the whole document. The `columns` and flat formats have no list in the template, so any returned list also prevents the stop, even under a key that is not in the template. An empty template, which is what extraction without a schema has, never stops early.
- **Merging lists:** rows in which every value is empty are dropped at every level, because a model often returns the empty row of the template for a part without rows.
- **Retries:** the LLM clients already retry each call with a growing delay. A chunk counts as failed only after that.
- **Unreadable answers:** before Stage 1, `LLMEntityAdapter._parse_json_response()` returns `{}` when an answer is not valid JSON. With several calls that would look like a chunk without values. Stage 1 therefore makes this parser raise, and the extractor decides, with the same rules as #1058: one more request, then the document fails, or only the chunk when there are several. The rules are in the extractor and not in the adapter, so that they hold for each chunk and for package consumers.
- **Repeated request:** the original prompt with a short note at the end, and without the unusable reply. The changed prompt also avoids the same answer again at temperature 0.
- **Empty object:** `{}` is a common answer for a chunk that holds none of the values. After the second `{}`, the chunk counts as empty and not as failed, so that `entities_partial_docs_count` shows real losses only. If no chunk gives a usable reply, the document fails.
- **Deprecation warning:** operators are created again for each batch, so the warning is limited per node and job run. Without a job run, for example with `--validate`, each instance warns.
- **Packing:** pages are added to a chunk in order until the next page would exceed the budget. Pages are joined with `--- page break ---`.
- **Prompt addition:** only paged calls get an extra instruction that explains the `=== PAGE n ===` markers and table rows that continue across pages.
- **Layout text:** words are sorted by `y0` and grouped into lines with a tolerance of 6 points, then sorted by `x0`. The gap between two words becomes `max(1, floor(gap / average character width))` spaces, which keeps columns apart.

### 12.3 Grounding (Stage 3)

1. Flatten the extracted object to scalar paths, for example `invoice_header.invoice_number` and `line_items[0].amount`.
2. Search windows of 1 to 12 words for an equal value (confidence 1.0).
3. If there is none, search for a contained value (confidence 0.85).
4. The box is the envelope of the matched words, rounded to two decimals in the record.

For numbers, remove currency and percent signs on both sides before the comparison. For a value in the form `YYYY-MM-DD`, parse each window that looks like a date. A date is clear when the month is a word, when the year comes first, or when one of the two other numbers is above 12 or both are equal. Skip `true` and `false`.

The result, which package consumers can read directly, is a plain dictionary:

```json
{
  "pages": { "1": { "width": 595.0, "height": 842.0 } },
  "fields": {
    "invoice_number": { "status": "found", "page": 1, "bbox": [375.78, 68.02, 428.89, 74.02], "matched_text": "INV-102", "confidence": 1.0 },
    "line_items[0].amount": { "status": "not_found", "page": null, "bbox": null, "matched_text": null, "confidence": 0.0 }
  }
}
```

It is empty when there is no layout. The `docling` provider also fills it: `page` is set, `bbox` is null and `status` is `not_found`.

Page hints limit the search to the pages of the chunk that produced the value. Matching uses an index over normalised words, because a linear scan per field is too slow for long documents.

### 12.4 How Docling Serve returns results (Stages 6 and 7)

| Delivery | When | Response | Page images |
|---|---|---|---|
| Presigned URLs | Artifact storage is enabled on the server and `presigned_url` is allowed | `documents[].artifacts[]` with `artifact_type`, `mime_type`, `uri`, `url_expires_at` | `resource_bundle` with `referenced`, or data URIs in the JSON artifact with `embedded` |
| Inline | Artifact storage is off, and on older servers | `document.json_content`, `document.md_content` | Data URIs in `json_content` with `embedded` |
| Zip body | `target_type=zip` | Binary | Not requested by this client; not supported |

| Source | Request options |
|---|---|
| `inline` | `include_page_images=true`, `images_scale=<page_images_options.scale>`, `image_export_mode=embedded`, `to_formats` includes `json` |
| `bundle` | `include_page_images=true`, `images_scale=<page_images_options.scale>`, `image_export_mode=referenced`, `to_formats` includes `json` |

- `DoclingServeClient._build_options()` sends a fixed `images_scale` of 2.0 unless the caller sets it. With page images on, the adapter always sends `page_images_options.scale`, so that `pixel = point * scale` holds for both providers. With page images off, the request is unchanged.
- The server turns page images off when `image_export_mode` is `placeholder`, which is this client's default. The mode must therefore be set.
- `include_images` defaults to true in this client. Unless the user set it, it becomes false when page images are on. With `true` the markdown changes and the payload grows.
- `GET /v1/capabilities` returns `targets.default`, `targets.allowed`, `image_export_modes` and `features.artifact_storage`. The endpoint can be disabled or missing. The client method uses a short timeout, returns `None` on any failure and never raises. The adapter reads it once, under a lock.
- A mode that the server does not allow is rejected with HTTP 422.
- **Bundle layout:** the exported documents are at the root of the zip, and images are in a subdirectory. Read the first `.json` member by sorted name and resolve `pages.<n>.image.uri` inside the archive. Treat it as a POSIX path: decode it, normalise it with `posixpath`, reject backslashes, drive letters, absolute paths and parent segments, and look it up in the list of members. Do not rely on image file names. Documents without images have no bundle, which is normal.
- **Page keys** in the JSON are strings. Reject keys that are not positive integers.
- `.txt` files never reach the server and have an empty `image_path`.

### 12.5 Page images with the Docling library (Stage 5)

- `generate_page_images` is false by default for PDF pipelines and true for VLM. `images_scale` defaults to 1.0. Both must be set in every options branch:

| Branch | Work |
|---|---|
| Default (`converter_config=None`) | Build explicit PDF and image options, because the default converter renders no pages |
| Non-default OCR | Set both on the existing options |
| GPU (`ThreadedPdfPipelineOptions`) | Set both on the existing options |
| VLM | Set both, so that `scale` is honoured |
| Audio and video | Not applicable; `image_path` is empty |

- Read `result.document.pages` in page order. Encode, store and release one page before the next. Skip pages without an image.
- The converter pool key covers all option values, so runs with and without page images never share a converter.

### 12.6 Storing page images (Stage 5)

- Images are stored inside `extract_single_document`. Only `image_path` and a page count are returned, because results cross thread and process boundaries.
- With `use_processes: true`, the worker builds the storage adapter from picklable configuration. A live client is never pickled.
- `SessionInfo` is thread-local. `transform()` reads `job_run_id` in the calling thread, decides once whether an `adhoc-<uuid>` is needed, and passes the result to the workers as a plain string. Workers never read `SessionInfo`, because in another process or thread it would be empty and each document would get its own `adhoc-<uuid>`.
- `doc_uuid` is a new UUID for each attempt, so a retry never overwrites earlier output. It is never read from input. `job_run_id` must match `^[A-Za-z0-9._-]+$` and must not be `.` or `..`.
- A page must start with the PNG signature `\x89PNG\r\n\x1a\n`.
- `delete_prefix` of the storage adapter checks generic path safety: not empty, relative, no `..`, and resolved strictly inside `base_dir`, never `base_dir` itself. It does not know about page images.
- `page_image_keys` checks that a prefix has the form `results/<run>/<doc_uuid>/`, and the persister calls this check before `delete_prefix`. A run directory is therefore never deleted.
- The filesystem adapter writes to a temporary file and then calls `os.replace`. It uses the default permissions and does not widen them. The base directory is `get_data_path()`.
- The registry follows the existing `ContentStorageFactory` pattern. `ContentStoragePort` is not extended, because it is text-only and has other users.
- `image_path` is added in two places: `_run_streaming_pipeline` and `TextExtractionPort._apply_extracted_content`. Both must drop failed rows from it in the same way as from the other columns.

### 12.7 Limits and logging

| Limit | Value |
|---|---|
| One page image | `max_page_mb`, 32 |
| All image data of a document, also the bundle download | `max_document_mb`, 512 |
| Entries in a bundle | 5,000 |
| Text result download | 512 MB |

- The options are validated like `max_input_tokens`. `bool` is a subclass of `int` in Python, so reject it first. Check `scale` with `math.isfinite`. Reject `max_page_mb` above `max_document_mb`. `page_images` and `allow_insecure_http` must be real booleans, because the text `"false"` is true in Python. `source` must be one of its listed values. Unknown keys in `page_images_options` are errors, so that a typing mistake is not ignored.
- `artifact_fetcher.py` is used for images and for text results. The only difference is that text results accept `http:` without a setting. The next three rules are merged with #1068 for text results, in `_NoCredentials`, `_fetch_artifact` and `_is_link_local` of `docling_serve_adapter.py`. Stage 7 moves them to `artifact_fetcher.py`, so that page images follow them too.
- **No credentials:** pass an `auth` object that returns the request unchanged. `requests` then does not read a netrc file. Do not set `trust_env = False`: it also drops `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` and `REQUESTS_CA_BUNDLE`, which many networks need.
- **No redirects:** pass `allow_redirects=False` and treat a 3xx answer as a failure. `requests` looks for netrc credentials again for the target of a redirect, even with the `auth` object.
- **No link-local addresses:** resolve the host and reject it when an address is link-local (`169.254.0.0/16`, `fe80::/10`) or `fd00:ec2::254`, where cloud machines offer credentials. Other private addresses stay allowed, because object stores often run inside the network. A name that does not resolve locally is left to the proxy. The check does not cover a name whose address changes between the check and the request, so production setups should reach Docling Serve over HTTPS.
- Check the declared entry size first, and enforce the limit again while reading, because the declared size can be wrong.
- Downloads go to a spooled temporary file that is closed in a `finally` block. TLS verification follows `verify_ssl`.
- HTTP client exceptions contain the URL in their text. Catch them in `artifact_fetcher.py` and raise a new error with the status or error class only, `from None`, so that the URL is not in the traceback either.
- Log document ids, page counts and error classes only. Do not log URLs, tokens, credentials or file contents.
- A PDF or image without page images logs a warning. For other formats the message is at debug level.

### 12.8 Test files

Paths are under `tests/unit/operators/extract/` unless noted.

| File | Covers | Stage |
|---|---|---|
| `services/test_page_chunker.py`, `services/test_layout_aware_entity_extractor.py` | Budget, markdown and page chunks, merging, early stop, failures | 1, 4 |
| `adapters/outbound/entity_extraction/test_llm_entity_adapter.py` | Validation, `max_doc_chars`, prompt of a document that fits | 1 |
| `services/test_kvp_entity_builder.py` | Every record case, inverse | 2 |
| `tests/unit/operators/entity_curation/test_entity_curation_operator.py` | List input, object rejected | 2 |
| `domain/test_page_models.py`, `services/test_docling_layout_parser.py`, `services/test_layout_sources.py`, `services/test_page_data_store.py` | Layout, coordinates, table cells, lookup, take-once | 3 |
| `services/test_document_grounder.py` | Match rules, page hints, envelope box | 3 |
| `services/test_spatial_layout_builder.py` | Line grouping, spacing | 4 |
| `services/test_page_image_keys.py`, `services/test_page_image_persister.py` | Keys, PNG check, cleanup | 5 |
| `tests/unit/storage/test_binary_file_system_storage.py`, `tests/unit/storage/test_binary_storage_factory.py` | Atomic write, traversal, symlinks, selection order | 5 |
| `adapters/outbound/text_extraction/test_docling_adapter.py` | Options in every branch, one page at a time | 5 |
| `services/test_page_image_inline_reader.py`, `adapters/outbound/text_extraction/test_docling_serve_adapter.py` | Data URIs, both response shapes, source selection, 422 | 6 |
| `tests/unit/common/clients/test_docling_serve_client.py` | Request unchanged when off, capabilities | 6 |
| `services/test_artifact_fetcher.py`, `services/test_page_image_bundle_reader.py` | Schemes, limits, redirects, unsafe and corrupt archives | 7 |
| `test_extract_operator.py` | Both table paths, mixed failures, metadata, `use_processes` | 2 to 6 |

Archives and PNGs for tests are built in memory. No large binaries are committed.
