# Migration Guide: v2.2 to v3.0

## Overview

This guide describes how to upgrade from `docling-pipelines` **v2.2** to **v3.0**.

**Upgrade complexity**: Low

---

## Changes Summary

| # | Area | What changed | What to do |
|---|------|--------------|------------|
| 1 | `extract_operator`, LLM entity extraction | Long documents are processed in several LLM calls instead of being cut off | Check the number of LLM calls |
| 2 | `extract_operator`, flow JSON | `entity_extraction.max_doc_chars` is deprecated | Use `entity_extraction.max_input_tokens` |
| 3 | `extract_operator`, LLM entity extraction | A document without a usable reply from the model is recorded as failed | Check `failed_docs` after the upgrade |

---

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
