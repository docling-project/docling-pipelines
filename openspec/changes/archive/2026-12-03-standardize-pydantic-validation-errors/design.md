# Design

## Context

`sanitize_exception` already owns exception rendering, including Pydantic `ValidationError` diagnostics. Some adapters need a list of errors and had their own formatters. Those formatters can share rendering without sharing provider-specific validation policy.

## Goals / Non-Goals

- Reuse one renderer for configuration errors and preserve the user's ability to identify the invalid field or constraint.
- Fix the configuration error paths listed in the proposal. Do not change generic SDK error handling, failure accounting, or traceback policy for other errors.

## Decisions

1. **Keep rendering in `exception_sanitizer.py`.** Use the Pydantic location, error code, and message; do not read diagnostic input, context, or documentation URLs. Render list indexes with brackets, missing fields as `<path> is not provided`, and other field errors as `<path>: <message>`. Normalize the `value_error` prefix and preserve custom error wording. Callers can omit error types they already report separately, such as Hugging Face's unknown-key errors.
2. **Remove sensitive values at the source.** Pydantic's message may itself contain validator-authored text. The Web source identifies the invalid URL by index, and Weaviate identifies an unresolved credential reference by field. Neither message includes the rejected value.
3. **Apply rendering at the affected boundaries.** `FlowValidator` uses the existing sanitizer when operator construction or `validate()` raises unexpectedly. The named lazy fetch, OCR, and ACL sites handle direct Pydantic configuration errors before logging. The ACL factory and SharePoint adapter create their usual error type and raise it after the handler exits, so that the original Pydantic error is not attached to the replacement's traceback.

## Risks / Trade-offs

- Weaviate errors no longer repeat the name of an unresolved credential environment variable. Users can look up the reference in the named field.
- The formatter preserves validator-authored messages; it is not a general-purpose secret scrubber. Generic SDK messages, traceback propagation outside the listed configuration paths, and exception-chain detection retain existing behavior.

## Migration Plan

No migration. Validation status, codes, warnings, and response schemas are unchanged.
