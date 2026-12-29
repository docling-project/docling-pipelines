# Proposal

## Why

A schema for entity extraction describes each field: a name, a description and often a type. The LLM providers send the model only the name and `extraction_instructions`. The rest is dropped without a message.

- All 484 fields of the bundled document classes have a description, and only 20 have instructions.
- The documented short form, `"total": "float"`, loses its type.

The model has to guess, so a field `star_rating` of type `integer` can come back as `1-star`. A SQL query over the extracted columns cannot add up or compare such values.

## What Changes

- The prompt lists the description of each field, next to its instructions.
- For number, boolean and date types, the prompt says how to write the value: a number without unit or currency, `true` or `false`, `YYYY-MM-DD`.
- This works for all schema formats that the LLM providers accept: `fields`, `columns` and the short form.
- A reply without a JSON object, or with none of the requested fields, is asked for once more. Then the document fails. Until now it was stored as a document without values, and the run reported no error.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/extract-operator`: the extraction prompt uses the description and the type of a field.

## Impact

**Layers affected:** backend-only, `llm_entity_adapter.py` and its unit tests, and the operator README. No API, configuration or flow JSON changes. Prompts of schemas with descriptions get longer.

## Non-goals

- Checking or converting the values that the model returns.
- Typed columns for `expand_extracted_data`. They stay text, because other types would not fit tables that already exist.
- The `docling` provider, which builds its own templates.
- Sending the `examples` of a field, which a model could copy into its answer.
