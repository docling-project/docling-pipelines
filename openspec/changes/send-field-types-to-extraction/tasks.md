# Tasks

## 1. Prompt

- [x] 1.1 [backend] Add the description and the format of the type to the field notes in `llm_entity_adapter.py`, for all schema formats. Verify: unit tests for `fields`, nested fields, `columns`, the short form, types with a size, unknown types, and fields without notes.
- [x] 1.2 [backend] Let a format win over the rule to copy values exactly. Verify: unit test on the prompt.

## 2. Unusable replies

- [x] 2.1 [backend] Ask once more when a reply holds no JSON object or none of the requested fields, then fail the document. Verify: unit tests for text, cut-off JSON, a list, an empty reply, `{}` and an inner object.

## 3. Verification

- [x] 3.1 [backend] Compare extracted values with the known values of real documents before and after the change, for a schema with types and for a bundled document class.
- [x] 3.2 [backend] Describe the field settings in `docs/operators/extract/extract_operator_readme.md`.
