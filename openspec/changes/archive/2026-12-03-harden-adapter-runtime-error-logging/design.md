# Design

## Context

The Google Drive ingest adapter owns the lazy binary fetch fallback. Its broad runtime handler logs the original exception with `logger.exception()`, which also renders the traceback. The SharePoint ACL adapter owns MSAL token acquisition. A token rejection currently becomes an `ExternalServiceError` containing response fields; that text can reach permission warnings, connection checks, or the ACL caller. The existing log scrubber can still remove registered values, but it does not make arbitrary SDK text safe.

## Goals / Non-Goals

- Emit actionable diagnostics for these two outbound operations without sending SDK text to callers or logs.
- Preserve configuration diagnostics, return values, error type/code, success paths, and the operator-to-adapter boundaries. Do not add policy to the domain, application services, ports, orchestrator, or shared logging utilities.

## Decisions

1. **Use application-owned diagnostics, not post-hoc text redaction.** Include the provider and operation and, where already available and approved for logging, a local correlation identifier. Do not copy URLs, filenames, raw provider IDs, response contents, or exception strings into the new failure messages. Keep SDK verbosity settings and the existing secret scrubber unchanged. Do not add a new exception taxonomy or require classification to succeed before suppressing raw SDK text.
2. **Google Drive: separate model validation from runtime use.** Preserve the existing direct `GoogleDriveSourceConfig` validation diagnostic and `None` fallback. Treat failures from service setup, lookup, export and download as untrusted regardless of their Python type. At the existing lazy-fetch boundary, log a fixed failure message with `logger.error()` and no `exc_info` or stack information, then return `None`. Do not change other Drive operations or lower-level helpers that are shared by them.
3. **SharePoint: normalize at token acquisition, before any caller sees the error.** Keep the missing-MSAL dependency guidance and successful token/cache flow. Report rejected and unusable results with fixed messages; do not interpolate either OAuth error field. Catch SDK failures around client construction and token acquisition, then raise the existing `ExternalServiceError` with `ACL_AUTHENTICATION_FAILED` and a fixed message outside the SDK handler so it does not chain the original SDK error. This also protects callers that format or log the replacement error later. Keep caller fallback behavior unchanged rather than adding special cases to every warning site.

## Risks / Trade-offs

- SDK details and raw tracebacks are intentionally lost at these boundaries. Preserve the operation, provider, and existing failure semantics so the diagnostic still identifies what to investigate. Do not restore raw SDK text at debug level.
- These changes do not inspect SDK-internal logs, other adapter operations, or previously emitted logs. They do not claim to prevent every credential leak.

## Migration Plan

No migration or configuration change. Update tests that assert the previous raw diagnostic text to assert the new safe wording and unchanged outcome.

## References

- [OWASP Logging Cheat Sheet: Data to exclude](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html#data-to-exclude) — exclude credentials and access tokens while recording useful event context.
- [Python logging reference](https://docs.python.org/3.12/library/logging.html#logging.Logger.exception) — `logger.exception` includes exception information; editing the message does not remove the traceback.
- [Microsoft MSAL Python error handling](https://learn.microsoft.com/en-us/entra/msal/python/advanced/msal-error-handling-python) — unsuccessful token responses may include `error` and `error_description` fields.
- [OpenTelemetry exception log conventions](https://opentelemetry.io/docs/specs/semconv/exceptions/exceptions-logs/) — exception messages can contain sensitive information.
