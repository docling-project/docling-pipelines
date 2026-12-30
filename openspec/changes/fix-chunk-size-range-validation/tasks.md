# Tasks

## 1. Shared helpers

- [x] 1.1 [frontend] Extract `isOutOfRange` and `buildRangeText` from `ProviderFieldsForm.tsx` to `shared/rangeValidation.ts`; verify provider form tests still pass.

## 2. Chunker validation

- [x] 2.1 [frontend] Add `CHUNK_SIZE_RANGE` to Chunker constants and `chunkSizeValidation.ts` helpers.
- [x] 2.2 [frontend] Show the inline range message on the chunk size input and use the constants for `min`/`max`.
- [x] 2.3 [frontend] Narrow `chunkSize` with a `typeof` check (no `as number | string` cast) and read `chunk_type`/`chunk_size` through `CHUNKER_ATTRIBUTE` in `hasInvalidChunkSize`.

## 3. Save gating

- [x] 3.1 [frontend] Add `saveValidation.ts` and use it in `CommonPropertiesWrapper` and `CommonPropertiesPanel`.

## 4. Backend validation (#449)

- [x] 4.1 [backend] In `chunker_validator.py`, apply the 500-5000 character `chunk_size` range only when `chunk_type` is Simple (commit `ffba4429`).
- [x] 4.2 [backend] Add unit tests in `tests/unit/operators/chunker/test_chunker.py`: Hybrid 100-499 accepted, Hybrid above 2048 rejected, Semantic not range-checked.

## 5. Tests

- [x] 5.1 [frontend] Add regression tests for below/above range, boundaries, inline message, error clearing, chunk type switching, and Save enable/disable.
- [x] 5.2 [frontend] Add a test that non-numeric, non-string `chunk_size` values (`false`, `[]`) are not flagged.

## 6. Verification

- [x] 6.1 [frontend] Run vitest, `npm run lint`, TypeScript check, build, and `openspec validate fix-chunk-size-range-validation --strict`.
- [x] 6.2 [backend] Run `pytest tests/unit/operators/chunker/ -v` and the Python `pre-commit` hooks; record results below.

Validation (frontend): full frontend suite 179 files / 2627 tests passed; `tsc --noEmit` clean; `npm run lint` 0 errors, warning count unchanged vs upstream/main (305); strict OpenSpec validation passed.

Validation (backend): `pytest tests/unit/operators/chunker/` 149 passed. Python pre-commit on the changed files: ruff format, bandit, mypy, interrogate, detect-secrets, license header and secret-reveal guard passed. The only ruff finding is ISC004 at `tests/unit/operators/chunker/test_chunker.py:79`, in code this change does not touch.

## Workflow follow-up

- Archive after code review.
