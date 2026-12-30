# Design

## Context

`ChunkerPanelBody` renders chunk size with a Carbon `NumberInput` and static `min`/`max`, but supplies only the required-parameter error text, so an out-of-range value shows no message. Save-button state is computed in two places from `hasAnyRequiredParamMissing`: `CommonPropertiesWrapper.handlePropertyListener` (fires on every property change, including `chunk_type`) and `CommonPropertiesPanel.updateSaveButton` (on mount). Range display and checks already exist as private helpers in `ProviderFieldsForm` (#137). Operator metadata exposes a single chunk size range (100-5000, the union across types), so per-type ranges must come from the frontend.

## Goals / Non-Goals

Goals: inline message, Save gating, revalidation on chunk type change, single source of truth for ranges, reuse of the existing range helper and localized message, and backend validation that applies the same per-chunk-type ranges (#449).
Non-goals: other operator panels, overlap validation.

## Component hierarchy

```
CommonPropertiesWrapper (Elyra CommonProperties, propertyListener -> Save state)
  CommonPropertiesPanel (mount-time Save state)
    ChunkerPanelBody
      Dropdown        chunk_type
      NumberInput     chunk_size   <- invalid + invalidText (range message)
```

## Decisions

- Add `CHUNK_SIZE_RANGE` (`simple: 500-5000`, `hybrid: 100-2048`) to `Chunker/constants.ts`. The `NumberInput` `min`/`max` and the validation both read from it, replacing hard-coded literals.
- Add `Chunker/chunkSizeValidation.ts` with `getChunkSizeRange(chunkType)` (undefined for Semantic) and `isChunkSizeOutOfRange(...)`. These are pure functions usable by the panel and by Save gating.
- Extract `isOutOfRange` and `buildRangeText` from `ProviderFieldsForm.tsx` into `shared/rangeValidation.ts`, keeping the existing message IDs so `messages_en.json` is unchanged. The only change to `ProviderFieldsForm` is importing them.
- Reuse the `rangeAllowed` message as the inline text, consistent with provider fields.
- Add `PropertiesPanel/saveValidation.ts` exposing `shouldDisableSave(...)`. It combines `hasAnyRequiredParamMissing` with a small per-operator map of validators (currently only `chunker`). Both `CommonPropertiesWrapper` and `CommonPropertiesPanel` call it, so the two code paths cannot diverge.
- Revalidation on chunk type change is inherent: the panel derives validity from the current `chunk_type` and `chunk_size` on every render, and Elyra's property listener fires on `chunk_type` changes, which re-runs `shouldDisableSave`.
- The chunk size `onChange` guard changes from `n > 0` to "non-empty and finite", so 0 or a negative number is stored and flagged instead of being silently ignored (which previously left a stale valid value and an enabled Save button). Empty input is still ignored, as before.
- `isChunkSizeOutOfRange` narrows `chunkSize` to `number | string` with a `typeof` check instead of casting, so malformed values such as `false` or `[]` are treated as "not set" rather than being coerced to `0` by `Number(...)`. `hasInvalidChunkSize` reads keys through `CHUNKER_ATTRIBUTE.CHUNK_TYPE` and `CHUNKER_ATTRIBUTE.CHUNK_SIZE` rather than raw strings.
- Backend: `ChunkerValidator` in `chunker_validator.py` previously applied the 500-5000 character range (`CHUNK_MIN_SIZE`/`CHUNK_MAX_SIZE`) to every chunk type. The range check is now gated on `chunk_type == ChunkType.SIMPLE.value`. Hybrid is still validated by `validate_docling_chunker()` against 100-2048 tokens (`DOCLING_CHUNK_SIZE_MIN`/`DOCLING_CHUNK_SIZE_MAX`), and Semantic does not range-check `chunk_size`. This makes backend validation match the ranges enforced in the panel. The commit is `ffba4429`.

## Risks / Trade-offs

- Frontend range constants duplicate backend constants (`CHUNK_MIN_SIZE`, `CHUNK_MAX_SIZE`, `DOCLING_CHUNK_SIZE_MIN`, `DOCLING_CHUNK_SIZE_MAX`). They already existed as literals in the panel; centralizing them reduces drift. Per-type ranges are not exposed by metadata, so this is the lowest-risk option.
- Existing flows containing an out-of-range chunk size will now show an error and block Save until corrected. That matches run-time behavior.
- Backend: Hybrid flows with a chunk size of 100-499 and Semantic flows with a stored out-of-Simple-range chunk size, which were previously rejected, now pass validation. This is intended and matches what the operators actually support.

## Migration Plan

No data migration or dependency changes. Rollback is a revert of the frontend and backend validator changes.
