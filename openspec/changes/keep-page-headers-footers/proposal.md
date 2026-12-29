# Proposal

## Why

Extraction drops printed text without telling anyone. Docling marks page headers and footers as text outside the body, and its Markdown, HTML and plain text exports leave them out. The label is a guess of the layout model, and it can be wrong.

In a test set of 150 generated one-page invoices, the line `PAID - Paid date: ...` stands at the same place on 92 invoices. Docling 2.150.1 took it for a page footer on 3 of them, and on 4 of them when a docling-serve instance did the work. Docling 2.159.2 gave the same labels on the 7 invoices tried with it. The payment date is then missing from the text, from the extracted fields and from search.

How this was measured: each PDF was converted once with the default options, and the label of the line and the exported text were compared with the values the invoice was generated from.

## What Changes

- `text_extraction.provider_config.keep_page_headers_footers` (boolean, default `false`) for `docling_library` and `docling_serve`. When it is `true`, page headers and footers are part of the primary content and of every additional format.
- With `docling_library`, extraction logs how many lines it left out of a document. The text itself is not logged.

## Non-goals

- Correcting the label. That is the task of Docling's layout model.
- Guessing which footer matters, for example by its position or its wording.
- Changing documents that are already ingested. They have to be ingested again.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/extract-operator`: page headers and footers in the extracted content.

## Impact

- **Affected layers**: `backend-only`. No route, DTO, table or frontend component changes. The new setting appears in the operator metadata through the provider config schema.
- **Code**: `operator_utils.py`, the two Docling text extraction adapters with their config models, `text_extraction_adapter_factory.py` and `operator_constants.py`.
- **Existing flows**: extracted content does not change unless the setting is used.
- **Docs**: `docs/operators/extract/extract_operator_readme.md`, `docs/reference/OPERATORS.md`.
