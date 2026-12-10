# backend/extract-operator Specification

## Purpose
The extract-operator capability validates incoming document formats, converts supported binary documents into text and structured representations via Docling local or remote adapters, and emits PyArrow tables with extracted content columns and execution metadata.

In this specification, **Tier 1** means pure-Python Docling formats that require no extra packages or external binaries, and **Tier 4** means audio/video formats that require ASR dependencies and `ffmpeg`.

## Requirements

### Requirement: Tier 1 pure-Python format support in docling_library extraction
The extraction operator in `docling_library` mode SHALL accept all Tier 1 pure-Python Docling formats, covering tabular (`.csv`), publishing (`.epub`, `.tex`, `.latex`, `.adoc`, `.asciidoc`, `.asc`), email (`.eml`, `.msg`), subtitles (`.vtt`), web/markup (`.htm`, `.xhtml`, `.mhtml`, `.mht`, `.markdown`, `.text`, `.qmd`, `.rmd`), and OpenXML macro/template variants (`.pptm`, `.xlsm`, `.xltx`, `.xltm`).

#### Scenario: Unsupported Office variants are skipped
- **WHEN** an input document has extension `.dotx`, `.docm`, `.dotm`, `.potx`, `.ppsx`, `.potm`, or `.ppsm`
- **THEN** extraction skips it as unsupported because Docling 2.142.1's underlying Word and PowerPoint readers reject those formats' internal content types

#### Scenario: Tier 1 document passes pre-extraction extension validation
- **WHEN** an input `pa.Table` with columns `id`, `name`, and `path` (or `document_format`) contains rows with Tier 1 extensions such as `.csv`, `.epub`, `.eml`, `.tex`, `.adoc`, `.vtt`, `.mhtml`, or `.xlsm` in `docling_library` mode
- **THEN** the operator does not mark those rows as skipped in `skipped_docs` metadata and proceeds to extract them into the configured `doc_column` (default `content`) and `pages_processed` columns

#### Scenario: Tier 1 document without native page count receives estimated pages
- **WHEN** Docling returns a document with zero native pages for a Tier 1 format such as `.csv` or `.eml`
- **THEN** `pages_processed` is estimated from the extracted character count and is at least 1

#### Scenario: Unsupported extension is skipped and recorded in transform metadata
- **WHEN** an input `pa.Table` contains a document with an unsupported extension (e.g. `.xyz`)
- **THEN** the operator removes the skipped row from the output `pa.Table`, increments `skipped_docs_count`, appends an entry with `id`, `name`, and `reason` to `skipped_docs` in the returned transform metadata dictionary, and sets `node_status` accordingly

### Requirement: docling_serve mode keeps its original supported extension set
The extraction operator in `docling_serve` mode SHALL continue to accept only the original base extensions (`.pdf`, `.docx`, `.pptx`, `.xlsx`, `.md`, `.txt`, `.html`, `.png`, `.jpeg`, `.jpg`, `.tiff`, `.tif`, `.bmp`, `.webp`, `.gif`, `.jfif`), because remote Docling Serve support for Tier 1 formats is not verified.

#### Scenario: Tier 1 document is skipped in docling_serve mode
- **WHEN** the provider is `docling_serve` and the input `pa.Table` contains `data.csv` or `mail.eml`
- **THEN** the documents are skipped during extension validation and recorded in `skipped_docs` metadata

### Requirement: Support MKV and WebM video extraction
The extraction operator SHALL accept `.mkv` and `.webm` with the `docling_library` provider and route them through the video conversion pipeline. Conversion errors SHALL be reported per document.

#### Scenario: MKV and WebM are accepted
- **WHEN** an input document has a `.mkv` or `.webm` extension and the provider is `docling_library`
- **THEN** it proceeds to video conversion instead of being skipped as unsupported

#### Scenario: MKV and WebM remain unsupported by Docling Serve
- **WHEN** an input document has a `.mkv` or `.webm` extension and the provider is `docling_serve`
- **THEN** it is skipped as unsupported

#### Scenario: Video dependencies are unavailable but audio dependencies are installed
- **WHEN** audio dependencies are available and a supported video document cannot be converted because video dependencies are missing
- **THEN** audio remains accepted and the video conversion failure is recorded for the document

#### Scenario: ffmpeg is absent during video conversion
- **WHEN** video dependencies are installed but ffmpeg is absent from PATH
- **THEN** the video conversion failure is recorded through normal per-document failure reporting

### Requirement: Isolated temporary file routing for audio and video formats
During `docling_library` extraction, all audio and video extensions from both `InputFormat.AUDIO` and `InputFormat.VIDEO` SHALL be written to a uniquely named temporary directory (never the process working directory) before invoking conversion, using only the base name of the document, and the directory SHALL be removed after conversion completes or fails.

#### Scenario: Video binary content is written to an isolated temporary file for conversion
- **WHEN** `extract_content` processes binary content for a video file (`.mp4`, `.avi`, or `.mov`)
- **THEN** the binary payload is materialized to a file inside a newly created temporary directory for `DocumentConverter.convert()`, and that directory is removed after conversion completes

#### Scenario: Explicit document format determines the media suffix
- **WHEN** `document_format` is `mp4` and the name is `recording` or `recording.webm`
- **THEN** validation and extraction use `.mp4` and conversion receives a temporary file named `recording.mp4`

#### Scenario: Concurrent extraction of same-named media files does not collide
- **WHEN** two workers extract media documents that share the same `name` at the same time
- **THEN** each conversion reads its own payload from a distinct temporary directory and neither payload overwrites the other

#### Scenario: Path components in document name cannot escape the temporary directory
- **WHEN** a media document's `name` contains path separators or parent-directory segments (e.g. `../../clip.mp4`)
- **THEN** only the base name is used and the file is written inside the temporary directory

#### Scenario: Temporary directory is removed when conversion fails
- **WHEN** `DocumentConverter.convert()` raises while processing a media document
- **THEN** the temporary directory is removed and the failure is reported through the normal extraction error result

#### Scenario: Media document without a recognizable suffix is not routed to a temporary file
- **WHEN** an audio or video document has a `name` with no file suffix, no `document_format`, and magic-byte detection cannot identify it (audio/video signatures are not detected)
- **THEN** the document is skipped during extension validation and recorded in `skipped_docs` metadata, and no temporary file is created; if such a stream reaches `extract_content`, it is not written to a temporary file and no extension is appended to its name

### Requirement: ASR pipeline configuration for video formats
Enabling `use_asr_pipeline` on `docling_library` SHALL configure `InputFormat.VIDEO` alongside `InputFormat.AUDIO` when the Docling video classes are available, in both the standard converter path and the GPU converter path, applying the selected ASR model to both. Supported video extensions remain eligible without probing optional speaker-identification dependencies; conversion errors are recorded per document.

#### Scenario: ASR model configuration applies to both audio and video format options
- **WHEN** `use_asr_pipeline` is enabled on `docling_library` with an `asr_model_name` (e.g. `whisper_turbo`)
- **THEN** the converter format options configure both `InputFormat.AUDIO` and `InputFormat.VIDEO` with the resolved ASR model specification and record `asr_model_name` in extraction metadata on success

#### Scenario: ASR model name is omitted
- **WHEN** `use_asr_pipeline` is enabled and `asr_model_name` is omitted
- **THEN** the selected model is `whisper_turbo` for audio and video

#### Scenario: ASR model name is explicitly empty
- **WHEN** `use_asr_pipeline` is enabled and `asr_model_name` is an empty string or null
- **THEN** video is configured with Docling's default ASR model and audio retains its existing default behavior

#### Scenario: VLM and ASR are both enabled
- **WHEN** both `use_vlm_pipeline` and `use_asr_pipeline` are enabled without a standard pipeline GPU accelerator
- **THEN** PDF and image options use VLM while audio and video options use their ASR-backed pipelines

#### Scenario: VLM and standard pipeline GPU settings are combined
- **WHEN** the extraction configuration enables VLM and specifies a standard pipeline GPU device
- **THEN** adapter creation rejects the configuration instead of silently ignoring the GPU device or thread settings

#### Scenario: Missing video format option support degrades gracefully
- **WHEN** the installed Docling does not expose `VideoFormatOption`
- **THEN** `InputFormat.AUDIO` is still configured and a warning is logged

### Requirement: Magic-byte fallback detection for extensionless binary streams
When a document's `name` and `path` lack a file suffix, the extraction utility SHALL inspect magic bytes to infer `.epub` (ZIP container with `application/epub+zip` mimetype header) and `.webp` (`RIFF....WEBP` header) in addition to PDF, OpenXML Office, PNG, JPEG, GIF, TIFF, HTML, and UTF-8 plain text. The EPUB check SHALL run before the OpenXML `word/`, `xl/`, and `ppt/` checks.

#### Scenario: Extensionless email and MHTML need an explicit format
- **WHEN** an EML or MHTML document has no filename suffix and no `document_format`
- **THEN** extension validation skips it; if it reaches the fallback directly, UTF-8 text may be detected as `.txt` rather than its original format

#### Scenario: Extensionless EPUB stream is identified from ZIP mimetype header
- **WHEN** an extensionless document stream begins with a `PK` ZIP header containing `mimetypeapplication/epub+zip`
- **THEN** magic-byte detection resolves the extension to `.epub`, even if the archive also contains `word/` paths

#### Scenario: Extensionless WebP stream is identified from RIFF WEBP header
- **WHEN** an extensionless document stream begins with `RIFF` at bytes `0..4` and `WEBP` at bytes `8..12`
- **THEN** magic-byte detection resolves the extension to `.webp`

### Requirement: ExtractOperator PyArrow table and metadata contract
`ExtractOperator.transform(table)` SHALL accept a PyArrow `Table` containing document rows with binary content or source references, emit a PyArrow `Table` containing the configured primary `doc_column` and any requested `additional_formats` columns, and return `(tables, metadata)` with `total_docs_count`, `processed_docs_count`, and per-document failure/skip records.

#### Scenario: Successful extraction returns populated doc_column and metadata
- **WHEN** `ExtractOperator.transform(table)` processes a valid document row using `docling_serve` or `docling_library`
- **THEN** the output `pa.Table` contains the extracted text in `doc_column` (and any requested `additional_formats` columns) and `metadata` records `total_docs_count` and `processed_docs_count`

#### Scenario: Failed document extraction is recorded in metadata
- **WHEN** extraction fails for a document row
- **THEN** `ExtractOperator.transform(table)` records the failure in `metadata` via `record_failed_document()` with `doc_id`, `doc_name`, and `reason`

### Requirement: Docling Serve VLM preset pipeline configuration
When `text_extraction.provider` is `"docling_serve"` and `provider_config.vlm_pipeline` specifies a `preset` without a per-request remote `api` block, the operator SHALL submit `pipeline="vlm"` and `vlm_pipeline_preset=<preset>` to the Docling Serve conversion endpoint and SHALL omit standard OCR parameters.

#### Scenario: Preset-only VLM request forwards chandra_ocr2 preset
- **WHEN** `provider_config.vlm_pipeline` is configured with `{"preset": "chandra_ocr2"}`
- **THEN** the submitted Docling Serve request options include `pipeline="vlm"` and `vlm_pipeline_preset="chandra_ocr2"`, and omit `do_ocr`, `ocr_preset`, `ocr_mode`, and `ocr_languages`

#### Scenario: Empty vlm_pipeline object enables VLM with default preset
- **WHEN** `provider_config.vlm_pipeline` is configured as `{}`
- **THEN** the submitted Docling Serve request options include `pipeline="vlm"` and `vlm_pipeline_preset="granite_docling"`

### Requirement: Docling Serve per-request remote VLM API configuration
When `provider_config.vlm_pipeline.api` is provided for `docling_serve`, the operator SHALL enable remote services (`enable_remote_services=True`), set `pipeline="vlm"`, omit `vlm_pipeline_preset`, and forward `vlm_pipeline_model_api` (`url`, `params`, `headers`, `timeout`, `response_format`, and optional `prompt`/`concurrency`) as a JSON string in multipart/form-data, defaulting `response_format` to `"chandra_html"` for `chandra_ocr2` or `"markdown"` otherwise.

#### Scenario: Remote VLM pod URL and model are forwarded as JSON in multipart form-data
- **WHEN** `vlm_pipeline` is configured with `preset="chandra_ocr2"` and `api={"url": "http://chandra-vllm:8000", "model": "datalab-to/chandra-ocr-2", "api_key": "secret", "timeout": 300}` <!-- pragma: allowlist secret -->
- **THEN** the multipart form-data includes `pipeline="vlm"`, `enable_remote_services=True`, and `vlm_pipeline_model_api` (without `vlm_pipeline_preset`, which `docling-serve` forbids mixing) serialized as a JSON string with `url="http://chandra-vllm:8000/v1/chat/completions"`, `params={"model": "datalab-to/chandra-ocr-2"}`, `headers={"Authorization": "Bearer secret"}`, `response_format="chandra_html"`, and `timeout=300`

#### Scenario: Default response_format falls back to markdown for non-Chandra presets
- **WHEN** `vlm_pipeline` is configured with `preset="granite_docling"` and `api={"url": "http://vllm:8000"}` without `response_format`
- **THEN** `vlm_pipeline_model_api["response_format"]` defaults to `"markdown"`

#### Scenario: Existing /v1/chat/completions suffix is not duplicated
- **WHEN** `vlm_pipeline.api.url` already ends with `/v1/chat/completions`
- **THEN** `vlm_pipeline_model_api["url"]` preserves the URL without appending a duplicate `/v1/chat/completions` suffix

#### Scenario: Explicit params and headers are preserved alongside convenience fields
- **WHEN** `vlm_pipeline.api` provides `params={"model": "custom", "max_tokens": 12384}` and `headers={"X-Custom": "1"}`
- **THEN** `vlm_pipeline_model_api` preserves those keys without overwriting explicit `Authorization` or `model` values

### Requirement: Docling Serve VLM configuration validation and metadata exposure
`DoclingServeConfig` SHALL expose `vlm_pipeline` in `GET /api/v1/operators/metadata` and `POST /api/v1/validation/validate_flow`, rejecting invalid `vlm_pipeline` types, non-dict `api` blocks, or `api` blocks missing a non-empty `url`.

#### Scenario: Metadata endpoint exposes vlm_pipeline schema for docling_serve
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** the `extract_operator` metadata includes the `docling_serve` `vlm_pipeline` schema fields (`preset`, `api`)

#### Scenario: Missing url in vlm_pipeline.api fails validation
- **WHEN** `vlm_pipeline.api` is provided without a non-empty `url`
- **THEN** config validation fails with a descriptive `ValueError`

### Requirement: Docling Library OpenAI VLM engine uses standard model parameter
When `text_extraction.provider` is `"docling_library"` with `vlm_pipeline.engine="api_openai"`, the provider SHALL pass `"model"` (not `"model_name"`) in `ApiVlmEngineOptions.params`.

#### Scenario: OpenAI-compatible VLM request sends model key
- **WHEN** `vlm_pipeline` is configured with `engine="api_openai"`, `api_key="test-key"`, `model_id="datalab-to/chandra-ocr-2"`, and `api_base="http://localhost:8000"` <!-- pragma: allowlist secret -->
- **THEN** `ApiVlmEngineOptions.params` contains `"model": "datalab-to/chandra-ocr-2"` and does not use `"model_name"`

### Requirement: Thread-local DocumentConverter cache isolates distinct pipeline configurations
`_converter_cache_key()` SHALL compute a cache key that incorporates both the format option class (`pipeline_cls`) and serialized `pipeline_options` for each `InputFormat`, ensuring distinct VLM presets, VLM engines, and standard/OCR pipelines never share a cached `DocumentConverter`.

#### Scenario: Different VLM presets produce distinct converter cache keys
- **WHEN** `_converter_cache_key()` is called for `chandra_ocr2` and for `granite_docling`
- **THEN** the returned cache keys are different

#### Scenario: VLM pipeline and standard PDF pipeline produce distinct cache keys
- **WHEN** `_converter_cache_key()` is called for a `VlmPipeline` `PdfFormatOption` and a `StandardPdfPipeline` `PdfFormatOption`
- **THEN** the returned cache keys are different

#### Scenario: Identical pipeline configurations produce identical cache keys
- **WHEN** `_converter_cache_key()` is called twice with equivalent `format_options`
- **THEN** the returned cache keys are identical
