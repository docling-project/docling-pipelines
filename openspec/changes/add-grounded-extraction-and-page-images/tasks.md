# Tasks

Each numbered stage is one stacked PR. Do not start a stage before its prerequisites in `design.md` section 8 are met. Paths are relative to `src/docpipe/core/operators/extract/` unless they start with a top-level directory. Technical detail for each stage is in `design.md` section 12. Every stage ends with its documentation (`design.md` section 7) and verification tasks.

## 0. Approval and preparation

- [ ] 0.1 [both] Open the spec PR with the spec PR text of `design.md` 6.5, and get the maintainers' approval of the breaking change.
- [ ] 0.2 [backend] Coordinate with #981 before Stage 8. #994 is merged, and this branch contains it.
- [x] 0.3 [backend] Remove the text that `DocumentClassifierOperator` passes to `ExtractOperator` (D15), in a separate PR into `main`. Needed before Stages 3 and 5. Merged with #1030.
- [x] 0.4 [both] Decide the version of the release that ships all stages: v3.0.0.
- [x] 0.5 [backend] Download Docling Serve text results without credentials, redirects and link-local addresses (`design.md` 12.7), in a separate PR into `main`. Test with a netrc file, a proxy and a redirect. Merged with #1068.
- [ ] 0.6 [backend] Merge #1058 before Stage 1. Then remove its request loop from `LLMEntityAdapter`, because the extractor has the same rules for each call, and keep its prompt changes. Test that field notes count towards `max_input_tokens`.

## 1. Long documents without truncation

- [x] 1.1 [backend] Add `max_input_tokens` constants, validation (integer >= 1, no booleans), factory plumbing and operator metadata.
- [x] 1.2 [backend] Add markdown chunking in `services/page_chunker.py`: line boundaries, measured overhead, 256-token floor, no invented page numbers.
- [x] 1.3 [backend] Add `services/layout_aware_entity_extractor.py`: injected callables, merge rules, strict parser for answers that are not valid JSON, early stop for all three schema formats and never without a schema, repeated table header, chunk failure rules.
- [x] 1.4 [backend] Replace truncation in `LLMEntityAdapter.extract_entities_single`. Test the messages for a document that fits.
- [ ] 1.5 [backend] Map `max_doc_chars` to the content budget with one `DeprecationWarning` and log line per run. Mark it as deprecated in metadata. Open the tracking issue labelled `deprecation`.
- [x] 1.6 [backend] Add `entities_partial_docs_count` to node metadata with a `SUM` aggregation strategy and tests, on the streaming path, in `EntityExtractionService` and in `_consolidate_metadata`.
- [x] 1.7 [backend] Update the Stage 1 documents, sample flows, example and notebook. Start the migration guide. Put the Stage 1 text of `design.md` 6.5 in the PR.
- [x] 1.8 [backend] Verify: extract and entity curation unit tests, `ruff`, `mypy`, `--validate` on changed sample flows.
- [x] 1.9 [backend] Repeat a request once after an unusable reply, without the reply. Apply the failure rules for one call and for several, and count an empty object as an empty part.
- [x] 1.10 [backend] Let a later `true` replace an earlier `false`, and do not stop early while a value is `false`.

## 2. Key-value entity output

- [x] 2.1 [backend] Find every reader of the `entities` column in `src`, `examples`, `sample_flows`, notebooks and tests, and list them in the PR.
- [x] 2.2 [backend] Add `services/kvp_entity_builder.py` with the record builder and its inverse. Cover each row of the record table in `design.md` 3.2, and the round trip.
- [x] 2.3 [backend] Write records on the streaming path of `ExtractOperator` and in `EntityExtractionService`, for every provider. Merge the pages of the `docling` provider in `DoclingEntityAdapter` and report page errors and partial documents as specified. Write `[]` for rows without values. Keep `expand_extracted_data` on the extracted object.
- [x] 2.4 [backend] Read key-value records in `EntityCurationOperator` and fail a document with any other format. Do not log entity values, only counts and field names. Curate a document with an empty list, given as `[]` or as text, and skip one with null or `""`. Move the existing curation tests to records. Test a document class with scalars, transformations and an array table.
- [x] 2.5 [backend] Update the operator metadata description of `entities`, the affected tests, and the Stage 2 documents and examples. Document the effect on `entity_store`. Put the Stage 2 text of `design.md` 6.5 in the PR, with a link to the spec PR.
- [x] 2.6 [backend] Verify: extract and entity curation unit tests, curation integration test, `ruff`, `mypy`.

## 3. Grounding

- [ ] 3.1 [backend] Generate Docling JSON fixtures with the pinned version: paragraphs, a table, a multi-page table, both coordinate origins, a DOCX.
- [ ] 3.2 [backend] Add `domain/page_models.py` and `services/docling_layout_parser.py`, reading table cells through `bbox`. Confirm how Docling reports a multi-page table, and skip cells whose page is ambiguous. Test pickling.
- [ ] 3.3 [backend] Add `collect_page_data` to the text port. Request JSON in `DoclingServeAdapter` (inline and artifact results) and export it in `DoclingAdapter`, only when needed. Drop raw JSON after parsing.
- [ ] 3.4 [backend] Add `supports_page_data` and `pages_data` to the entity port. Pass the argument only to adapters that support it.
- [ ] 3.5 [backend] Add `services/page_data_store.py` and use it in `_run_streaming_pipeline`. Release finished futures. Clear the store when the run fails.
- [ ] 3.6 [backend] Add `services/layout_sources.py` and content reuse for entity-only nodes, with one warning per run.
- [ ] 3.7 [backend] Add `services/document_grounder.py` with a normalised word index, numeric comparison without currency and percent signs, comparison of clear dates, no search for booleans, and whole-word containment.
- [ ] 3.8 [backend] Pass grounding to the record builder on the streaming path and in `EntityExtractionService`, so records carry page, box, confidence and status. Test mixed success and failure.
- [ ] 3.9 [backend] Run the benchmark in `design.md` section 9 and record the result in the PR.
- [ ] 3.10 [backend] Add the import-surface test and a test that uses the extractor with a custom LLM function.
- [ ] 3.11 [backend] Update the Stage 3 documents, including the grounded extraction guide, and add the split-node sample flow.
- [ ] 3.12 [backend] Verify: unit tests, same-node and split-node integration tests with a fake LLM, a flow with a classifier before Extract, `ruff`, `mypy`.

## 4. Page-aware paging

- [ ] 4.1 [backend] Add `services/spatial_layout_builder.py` and page packing in `services/page_chunker.py`: page markers, splitting of oversized pages.
- [ ] 4.2 [backend] Use page chunks when layout exists. Pass page hints from chunks to the grounder.
- [ ] 4.3 [backend] Add `entity_extraction.max_pages` and `entities_page_limited_docs_count` with a `SUM` strategy.
- [ ] 4.4 [backend] Update the Stage 4 documents and verify as in 1.8.

## 5. Page images with docling_library

- [ ] 5.1 [backend] Add `BinaryStoragePort`, the filesystem adapter and the registry factory with the fallback rules. Test traversal, symlink escape and atomic writes, and that no page image rule is in the adapter.
- [ ] 5.2 [backend] Add `services/page_image_keys.py` and `services/page_image_persister.py`: safe run identifier, generated identifier when there is no run, PNG and size checks, the prefix check before a deletion, cleanup on failure.
- [ ] 5.3 [backend] Add `page_images` and `page_images_options` (`scale`, `max_pages`, size limits) to configuration and metadata. Test booleans, strings, fractions, `NaN`, infinity, a page limit above the document limit, `page_images` given as text, and unknown keys.
- [ ] 5.4 [backend] Set `generate_page_images` and `images_scale` for PDF and image formats in the default, OCR, GPU and VLM branches. Test that converter pool keys differ from runs without images.
- [ ] 5.5 [backend] Store images one page at a time inside `extract_single_document`. Remove `pages.*.image` before JSON export and layout parsing. Read `job_run_id` in `transform()` and pass it to the workers. Test with `use_processes: true` that all images are under the run.
- [ ] 5.6 [backend] Add `image_path` on both table assembly paths, with metadata and feature propagation. Handle existing content as specified.
- [ ] 5.7 [backend] Add the overlay test: ground a value, scale its box and check the region of the stored image. Include a PDF and an image input. Move it to Stage 3 if Stage 5 merges first.
- [ ] 5.8 [backend] Update the Stage 5 documents, configuration examples and sample flow.
- [ ] 5.9 [backend] Verify: unit tests, an integration test with a small PDF and a DOCX, `ruff`, `mypy`.

## 6. Page images with docling_serve

- [ ] 6.1 [backend] Gate: on live servers with artifact storage on and off, confirm that embedded page images appear in the JSON and that markdown does not change. Record the server version.
- [ ] 6.2 [backend] Add `include_page_images` to `DoclingServeClient`, and send `page_images_options.scale` as `images_scale`. Test that a `scale` of 1.5 reaches the request. Test that the request is unchanged when the feature is off.
- [ ] 6.3 [backend] Add `services/page_image_inline_reader.py` with the data-URI checks.
- [ ] 6.4 [backend] Read images from inline and presigned JSON results in `DoclingServeAdapter`. Accept `source: auto | inline`, both resolving to `inline` in this stage, and reject other values.
- [ ] 6.5 [backend] Accept `referenced` in `image_export_mode` and override the mode when page images are on.
- [ ] 6.6 [backend] Update the Stage 6 documents and sample flow. Verify unit tests, the live integration test, `ruff`, `mypy`.

## 7. Bundle source and safe downloads

- [ ] 7.1 [backend] Add `services/artifact_fetcher.py`: scheme allow-list, the rules of 0.5 moved from `DoclingServeAdapter` with their tests, streamed size limit, no URL in errors. State in a comment what the address check does not cover (`design.md` 12.7).
- [ ] 7.2 [backend] Add `services/page_image_bundle_reader.py` with the archive checks. Test crafted, corrupt and inconsistent archives.
- [ ] 7.3 [backend] Add `source: bundle` and `allow_insecure_http` (boolean only). Let `auto` choose `bundle` from the server's capabilities, read once per adapter.
- [ ] 7.4 [backend] Use the fetch helper for text results in `DoclingServeAdapter`, with HTTP still accepted. Test the size limit, other schemes, redirects, credentials, and that no URL reaches logs or failure reasons.
- [ ] 7.5 [backend] Measure peak memory for a large document with `inline` and `bundle`, and document when to use each.
- [ ] 7.6 [backend] Update the Stage 7 documents. Verify unit tests, a live test with artifact storage, `ruff`, `mypy`.

## 8. UI

- [ ] 8.1 [frontend] Replace the `max_doc_chars` field in the Extract panel with `max_input_tokens`, with the deprecation message for old nodes and removal of the old keys when the limit is edited.
- [ ] 8.2 [frontend] Add the `max_pages` field.
- [ ] 8.3 [frontend] Add the `page_images` switch to the text extraction section. Keep `page_images_options` from flow JSON untouched.
- [ ] 8.4 [frontend] Add validation, translated labels and accessible errors. Extend `Extract.test.tsx` for every scenario of the `properties-panel` spec.
- [ ] 8.5 [frontend] Update `docs/guides/UI_USER_GUIDE.md` and the migration guide.
- [ ] 8.6 [frontend] Verify: `npm run lint && npm run build`, frontend unit tests, and one flow created and run from the UI.

## 9. Completion

- [ ] 9.1 [both] Check that every requirement scenario has an automated test, or a documented reason why not.
- [ ] 9.2 [both] Finish the migration guide, run `openspec validate add-grounded-extraction-and-page-images --strict`, and archive the change.
