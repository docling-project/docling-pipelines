# Proposal: Harden adapter runtime error logging

## Why

Google Drive lazy binary fetch can log an SDK exception and its traceback verbatim, and SharePoint ACL token acquisition can include MSAL response text in a warning or propagated error. Both paths can emit credential-bearing text that was never registered with the secret scrubber. This backend-only follow-up is separate from Pydantic configuration error formatting in PR #627.

## What Changes

- Report failures during Google Drive service setup, metadata lookup, export or binary download using a fixed provider/operation message. Keep direct configuration validation diagnostics and the existing `None` fallback.
- Replace raw SharePoint OAuth rejection details and SDK exception text with fixed authentication diagnostics. Keep the existing authentication error type and code, without attaching the original credential-bearing traceback to the replacement.
- Verify the actual adapter diagnostics with synthetic, unregistered values while replacing only the SDK calls. Verify that existing success and failure outcomes are preserved.

## Non-goals

- Redesigning the global sanitizer, secret registry, logging configuration, or failure handling for other providers.
- Auditing every Google Drive or SharePoint path, changing SDK-internal logging, or changing PR #627's configuration messages.
- Changing permissions, authentication/caching, retry behavior, operator input/output schemas, REST routes, or the frontend.

## Capabilities

### Modified Capabilities

- `backend/secret-management`: specify what credential-bearing runtime failure diagnostics may contain for Google Drive lazy binary fetch and SharePoint ACL token acquisition.

## Impact

Backend outbound adapters for `ingest_source` (Google Drive) and the ACL operator (SharePoint), plus their unit tests. Diagnostic text changes only on the named paths. No dependencies, routes, or configuration options are added.
