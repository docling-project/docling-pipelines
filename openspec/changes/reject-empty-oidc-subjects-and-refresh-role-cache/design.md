# Design

## Context

- OIDC subject resolution falls back from `sub` to `preferred_username` (for providers that permit it) to `email` (when `email_verified` is `True`). Previously, if all candidate claims were absent or whitespace, `_resolve_oidc_username` returned `""`, allowing an empty canonical identity unless blocked downstream.
- `get_auth_settings()` is resolved per request and caches an `AuthSettings` snapshot. `_read_yaml_role_mapping()` already keyed its YAML parse cache on `(path, mtime_ns, size)`, but the outer `_cached_auth_settings` signature only checked `_AUTH_ENV_KEYS`, preventing `_read_yaml_role_mapping()` from running when only the YAML file changed.
- FastAPI `lifespan` initialized auth globals before entering its `try / finally` block, so a failure during storage, secrets, BFF, or listener startup skipped `_reset_auth_on_shutdown()`.

## Decisions

### D1: Shared `is_valid_username()` predicate and defense in depth
Define `is_valid_username(username: object) -> TypeGuard[str]` checking `isinstance(username, str) and bool(username.strip())` in `docpipe.api.auth.models` (re-exported in `docpipe.api.auth.ports` next to `is_reserved_username` without introducing a circular import with `dependencies.py`). Enforce it at every boundary:
- `_resolve_oidc_username` and `OAuth2Provider.reject_reserved_username` raise `ExternalServiceError` when the resolved subject or username is empty/whitespace.
- `oauth2_callback` and `POST /auth/login` raise `ExternalServiceError` (`502`) if an identity provider or authenticator returns a `User` with an invalid username. In `POST /auth/login`, this check is separate from `if user is None:` so a server-side authenticator fault never calls `record_failed_login` or counts toward client/user lockout.
- `create_access_token` raises `ValueError`, `verify_token` returns `None`, and `get_current_user`, `get_current_user_oauth2`, and `get_current_user_flexible` reject payloads without a valid username claim.

### D2: Include YAML stat key in `get_auth_settings()` signature
`_current_settings_signature()` combines `_current_env_signature()` with `_yaml_config_stat_key()` (`(path, mtime_ns, size)` or `None` when absent). Per-request cost is a single local `stat()` syscall while keeping immediate reload semantics in tests and runtime without re-parsing an unchanged YAML file. Document the standard coarse-filesystem limitation that an in-place edit preserving both `mtime_ns` and `size` can share a stat tuple.

### D3: Lifespan cleanup on an `AsyncExitStack`
`lifespan(app: FastAPI) -> AsyncIterator[None]` delegates startup steps to small helpers (`_initialize_platform_services`, `_create_bff_client`, `_register_custom_operators_path`, `_terminate_bff`) and registers each cleanup on an `AsyncExitStack` right after its resource is acquired. A failing startup step therefore releases only what already started, in reverse order, and one failing cleanup (for example `event_listener.stop()`) does not skip the others. `_reset_auth_on_shutdown()` is registered first, so it always runs. `event_listener.stop()` is registered only after `start()` returns; this is safe because `KafkaEventListener.start()` creates no consumer and no thread before `_thread.start()`.
