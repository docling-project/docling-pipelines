# Migration Guide: v2.2 to v3.0

## Overview

This guide describes how to upgrade from `docling-pipelines` **v2.2** to **v3.0**.

**Upgrade complexity**: Medium if you read the `entities` column, otherwise low

---

## Breaking Changes and Deprecations

| # | Area | What changed | What to do |
|---|------|--------------|------------|
| 1 | `extract_operator`, `entities` column | **Breaking:** JSON list of key-value records instead of an object (LLM providers) or a list of pages (`docling`) | Change code that reads the column |
| 2 | `entity_curation` | **Breaking:** accepts only key-value records | Extract older tables again, or convert them |
| 3 | `extract_operator`, LLM entity extraction | Long documents are processed in several LLM calls instead of being cut off | Check the number of LLM calls |
| 4 | `extract_operator`, flow JSON | `entity_extraction.max_doc_chars` is deprecated | Use `entity_extraction.max_input_tokens` |
| 5 | `extract_operator`, LLM entity extraction | A document without a usable reply from the model is recorded as failed | Check `failed_docs` after the upgrade |

---

## The `entities` column is a list of key-value records

**What changed:** all entity providers now write the same format, with one record for each value. There is no setting
for the old format.

**Before (v2.2), LLM providers:**

```json
{ "invoice_number": "INV-102", "line_items": [ { "description": "Cement", "amount": "175" } ] }
```

**After (v3.0)**, with some fields left out:

```json
[
  { "key": { "semantic_label": "invoice_number" }, "value": { "raw_text": "INV-102", "bbox": null }, "page_number": null },
  { "key": { "semantic_label": "line_items.description" }, "value": { "raw_text": "Cement", "bbox": null }, "page_number": null, "table_name": "line_items", "table_row_index": 0, "table_col_index": 0 },
  { "key": { "semantic_label": "line_items.amount" }, "value": { "raw_text": "175", "bbox": null }, "page_number": null, "table_name": "line_items", "table_row_index": 0, "table_col_index": 1 }
]
```

The full record is described under
[Entity Records](../operators/extract/extract_operator_readme.md#entity-records).

**What else is different:**

- All values are text, including booleans and the numbers of the `docling` provider.
- Empty or blank fields and empty lists outside tables have no record. An empty result is `[]`, not `{}`.
- The `docling` provider wrote `[{"page_no": 1, "extracted_data": {...}, "errors": []}]`. It now writes records that
  have the page in `page_number`. Page errors are in the log. A document fails when no page gives values and at least
  one page has an error. Before, it succeeded.
- The columns of `expand_extracted_data` are unchanged for LLM providers. The `docling` provider now creates them too.

### Read the records

**Python:**

```python
import json

from docpipe.core.operators.extract.services.kvp_entity_builder import kvp_entities_to_dict

entities = kvp_entities_to_dict(kvps=json.loads(row["entities"]))
invoice_number = entities.get("invoice_number")
```

**SQL:** a query such as `json_extract_string(entities, '$.invoice_number')` now returns null **without an error**. Use
`expand_extracted_data: true` to get one column for each field, or search the records. In DuckDB:

```sql
SELECT id, record ->> '$.value.raw_text' AS invoice_number
FROM (SELECT id, unnest(from_json(entities, '["JSON"]')) AS record FROM documents)
WHERE (record ->> '$.key.semantic_label') = 'invoice_number';
```

### Convert older tables

`entity_curation` fails a document whose `entities` value is an object. Extract the documents again, or convert the
values of the LLM providers:

```python
import json

from docpipe.core.operators.extract.services.kvp_entity_builder import build_kvp_entities

new_value = json.dumps(build_kvp_entities(extracted=json.loads(old_value)))
```

### Effects on curated entities

- A boolean that a document class copies without a transformation is now the text `"true"` or `"false"` in
  `transformed_entities`. The text `"false"` counts as true in Python and JavaScript, so compare it with the text.
- `entity_store` derives column types from the values, so new tables get a text column for such a field.
- `entity_store` accepts only curated entities. If its `entities_column` points to the output of `extract_operator`, put
  `entity_curation` before it.
- An empty list in the extracted data counts as a missing field. A target table that is filled from that list is then
  one object with null values, where it was an empty list before.

## Long documents are no longer cut off

**What changed:** with the `litellm` and `watsonx` entity providers, text after the first `max_doc_chars` characters
(default 8000) was ignored. Now the whole document is processed, in as many LLM calls as needed, and the results are
merged.

**What to expect:**

- Documents that were cut off before can now have more entities, and use more LLM calls and time.
- Documents that fit one call are still sent whole, in one call.
- The default limit is now 4096 tokens for the whole prompt, where one token is estimated as four characters.
- The node metadata has a new counter, `entities_partial_docs_count`, for documents where some calls failed.

There is no setting that brings the old cut-off back.

## `max_doc_chars` is replaced by `max_input_tokens`

`max_doc_chars` limited the document text only. `max_input_tokens` limits the whole input of one LLM call:
instructions, schema and document text.

**Before (v2.2):**

```json
{
  "entity_extraction": {
    "provider": "litellm",
    "max_doc_chars": 32000
  }
}
```

**After (v3.0):**

```json
{
  "entity_extraction": {
    "provider": "litellm",
    "max_input_tokens": 10000
  }
}
```

To convert a value, divide it by four and add the size of your prompt and schema. Usually a few hundred to two
thousand tokens are enough for these.

`max_doc_chars` still works for at least two more minor releases, now as the limit for the document text of each
call. It logs one deprecation warning per Extract node and run. When both are set, `max_input_tokens` is used.

## Unusable replies fail the document

**What changed:** when the model's reply was not valid JSON, or had none of the requested fields, the document was
stored without entities and counted as successful. Now the request is sent once more. If the second reply is unusable
too, the document is recorded in `failed_docs`.

**What to expect:**

- Some documents that looked successful are now reported as failed. Their entities were missing before, too.
- A document whose reply has the requested fields, all with null, still succeeds.
- A frequent cause is a `max_tokens` value that is too low, because it cuts the reply off.

---

## Getting Help

1. Check the [Troubleshooting Guide](../../TROUBLESHOOTING.md).
2. Search [GitHub Issues](https://github.com/docling-project/docling-pipelines/issues).
3. Open a new issue with the label `migration` if your problem is not already tracked.
