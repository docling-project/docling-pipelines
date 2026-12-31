# Proposal

## Why

`ExtractOperator` turns a document into text and entities but loses the link back to the page.

- **Silent data loss.** LLM entity extraction cuts every document at `max_doc_chars` (8,000 characters by default). Everything after the cut is ignored and only a log line says so.
- **No evidence.** An extracted value has no page number or position, so a reviewer cannot check it against the source.
- **No page to show.** The pipeline cannot save page renderings, so even a known position has nothing to be drawn on.

These are one capability. A value is verifiable when a consumer has the value, its box and the page image, and all three agree on page numbers and coordinates. This is one parent spec, delivered as stacked PRs.

## What Changes

- **Large documents are paged, not truncated.** A document over `entity_extraction.max_input_tokens` (default 4096) is split into several LLM calls and the results are merged. A `true` from a later call replaces an earlier `false`.
- **Unusable replies are repeated once.** When a reply has no JSON object or none of the requested fields, the request is sent once more. Then the document fails, or only the part when there are several. #1058 introduces this rule for a single call.
- **BREAKING: `entities` is a list of key-value records.** Each record holds a label, the value, its page number and its box. This is the only format, for all entity providers, with or without layout.
- **Extracted values are grounded.** When Docling layout data is available, each record gets a page number and a bounding box in PDF points (top-left origin).
- **Page scope.** `entity_extraction.max_pages` (default 1000) limits entity extraction to the leading pages. Extracted text stays complete.
- **BREAKING: curation reads only the new format.** `EntityCurationOperator` accepts the list of records and no longer accepts an object.
- **Optional page images.** `text_extraction.page_images: true` saves one PNG per page through a pluggable storage port and adds an `image_path` column. It works with `docling_library` and `docling_serve`.
- **Entity-only nodes reuse upstream text.** An Extract node with LLM entity extraction whose input already has the content column no longer converts the document again.
- **Extract converts documents after a classifier.** `DocumentClassifierOperator` no longer passes its extracted text to `ExtractOperator`, because that text has no layout. Such flows convert each document twice. This part is already merged with #1030.
- **Deprecated: `entity_extraction.max_doc_chars`.** `max_input_tokens` replaces it. The old parameter keeps working, with a warning, for at least two minor releases as `docs/guides/DEPRECATION_POLICY.md` requires, and is removed in a later change.
- **Bounded downloads.** Downloads of Docling Serve results get time and size limits, do not follow redirects, send no credentials and do not contact link-local addresses. For text results, the rules on redirects, credentials and link-local addresses are already merged with #1068.

Backward compatibility for the `entities` format is deliberately not provided. "Behaviour Changes" in `design.md` has the before and after structure, the migration steps, and the text for the "Breaking Changes" section of each PR.

## Capabilities

### New Capabilities
- `backend/entity-curation-operator`: accepted input format of the `entities` column.

### Modified Capabilities
- `backend/document-classifier-operator`: extracted text is no longer added to the output table.
- `backend/extract-operator`: token-budgeted extraction, layout hand-off, grounding, page scope, entity output format, page images and their storage.
- `frontend/properties-panel`: the Extract panel edits `max_input_tokens`, `max_pages` and `page_images`, and replaces `max_doc_chars` when the limit is edited.

## Non-goals

- Application-specific behaviour in the core: tenant or schema registries, provider-specific error rules, row stitching or totals checks for specific document types.
- A bundled object-store backend. The storage port and registry allow one to be added outside this repository.
- A viewer, HTML overlay, or REST endpoint that serves page images.
- Properties panel controls for `page_images_options`. They are set in flow JSON.
- Removal of `max_doc_chars`. It follows in its own change after the deprecation window.
- A setting that restores the object format of `entities`.
- Grounding for the `docling` (VLM) entity provider.
- Layout parsing from `dclx` or `doclang`.
- Image post-processing (thumbnails, re-encoding), and retention or cleanup of images when a job run is deleted.
- Changes to Docling, docling-core or Docling Serve.

## Impact

**Layer: full-stack.** Mostly backend, plus three fields in the existing Extract panel, delivered as the last stage. The panel is in scope because it writes `max_doc_chars` today.

- **Operators:** `extract_operator`, `entity_curation`, `document_classifier`. No code change in `entity_store`, but its input changes: see "Compatibility and migration" in `design.md`.
- **Storage:** new `BinaryStoragePort` with a filesystem adapter and a registry. New optional `page_image_storage` block in `docling-pipelines-config.yaml`.
- **REST:** no route or DTO changes. `GET /api/v1/operators/metadata` lists the new attributes and columns and marks `max_doc_chars` as deprecated.
- **Frontend:** the Extract custom panel (Carbon `NumberInput` and `Toggle`, existing layout). No `/ui` route, BFF proxy or Redux slice changes.
- **Dependencies:** none added.
- **Release:** v3.0.0, because of the two breaking changes.
- **Related PRs:** #994 (GPU OCR configuration in `docling_adapter.py`) is merged. #981 (OCR settings in the Extract panel) touches the same files as Stage 8. Land or rebase on it before that stage. #1058 (field descriptions, value formats and unusable replies) changes the same adapter as Stage 1 and merges first.
