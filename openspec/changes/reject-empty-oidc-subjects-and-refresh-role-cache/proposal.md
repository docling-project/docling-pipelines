# Proposal

## Why

- `_resolve_oidc_username` previously returned `""` when an OIDC token or userinfo document lacked a non-empty `sub`, allowed `preferred_username`, or verified `email` claim, and session token issuance/verification and FastAPI session dependencies did not enforce a non-empty string `username` claim.
- If a credential authenticator returned a `User` with a blank or whitespace-only `username`, `POST /auth/login` must treat that broken authenticator response as a server-side upstream fault (`502`) without incrementing the failed-login throttling counter for the caller.
- `get_auth_settings()` cached `AuthSettings` keyed only on environment variables, so editing `auth.role_mapping` in `docling-pipelines-config.yaml` did not take effect until an auth environment variable changed or the process restarted.
- `_initialize_auth_at_startup()` ran outside the `lifespan` `try / finally` block, leaving module-level authentication globals populated if a subsequent startup step failed.

## What Changes

- Reject OIDC identities without a resolvable non-empty subject claim (`ExternalServiceError`, mapped to `502` on `/auth/oauth2/callback`) and reject blank/whitespace usernames in `OAuth2Provider.reject_reserved_username`, `oauth2_callback`, `POST /auth/login` (`502` without calling `record_failed_login`), `create_access_token`, `verify_token`, and the current-user dependencies via a shared `is_valid_username()` helper.
- Include the `(path, mtime_ns, size)` stat tuple of `docling-pipelines-config.yaml` in `get_auth_settings()`'s cache signature so YAML `auth.role_mapping` edits invalidate the cached `AuthSettings` snapshot.
- Run `_initialize_auth_at_startup()` inside the `lifespan` cleanup scope so `_reset_auth_on_shutdown()` resets module-level auth globals even when a later startup step fails, while cleanly tearing down started resources.

## Impact

- Capabilities: `backend/auth-api`.
- Behavior changes:
  - OIDC logins with no resolvable non-empty subject claim and credential/OIDC logins returning blank usernames now fail with `502` without minting a session cookie (and without counting toward failed-login lockout on `POST /auth/login`).
  - Tokens lacking a non-empty string `username` claim are rejected across token creation, verification, and auth dependencies.
  - Changes to `auth.role_mapping` in `docling-pipelines-config.yaml` refresh `get_auth_settings()` without an environment variable mutation or restart.
