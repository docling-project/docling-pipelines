# Tasks

## 1. Share configuration error rendering

- [x] 1.1 Use the shared formatter in the sanitizer, VectorDB, Weaviate, Hugging Face HAP, Presidio, and Watsonx. Verify the location, wording, omitted Pydantic diagnostics, and provider-specific behavior in the formatter and provider tests.
- [x] 1.2 Stop the Web and Weaviate validators from reflecting the rejected URL or credential environment reference. Verify with the provider regression tests and align the Weaviate spec and design.

## 2. Handle configuration errors at their output boundaries

- [x] 2.1 Use the existing sanitizer in the `FlowValidator` exception fallback. Verify that the API, CLI, and flow manager do not expose the rejected input.
- [x] 2.2 Sanitize direct `ValidationError`s on the Box and Google Drive lazy-fetch and Docling OCR option paths. Verify the existing fallback and the absence of rejected input and tracebacks in the emitted logs.
- [x] 2.3 Sanitize direct `ValidationError`s in the ACL factory and SharePoint adapter. Verify that logs and replacement exceptions, including formatted tracebacks, omit the original rejected input.

## 3. Verify integration

- [x] 3.1 Run the affected unit tests, strict OpenSpec validation, and Ruff lint and formatting checks.
