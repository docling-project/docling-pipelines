# Tasks

## 1. Authentication & Identity Validation

- [x] 1.1 Add `is_valid_username()` helper and enforce non-empty string usernames across `jwt_handler.py`, `dependencies.py`, `oauth2_provider.py`, `oauth2_routes.py`, and `main.py`.
- [x] 1.2 Raise `ExternalServiceError` (`502`) without calling `record_failed_login` when an authenticator returns a blank/whitespace username in `POST /auth/login`; document `Raises: ExternalServiceError` on `_resolve_oidc_username`.
- [x] 1.3 Cover empty/whitespace/non-string usernames across `test_oauth2_provider.py` (Google, Azure AD, Generic OIDC), `test_oauth2_routes.py`, `test_auth_routes.py`, `test_jwt_handler.py`, and `test_dependencies.py`.

## 2. Settings Cache & Lifespan Teardown

- [x] 2.1 Include `_yaml_config_stat_key()` in `_current_settings_signature()` in `src/docpipe/api/auth/config.py`, document coarse-mtime limits, and verify reload in `tests/unit/auth/test_role_mapping.py`.
- [x] 2.2 Keep `lifespan` startup inside guaranteed teardown in `src/docpipe/api/main.py` with full type annotations and unit tests in `tests/unit/api/test_app_startup.py` for storage failure, listener `start()` failure, BFF termination on late startup failure, and BFF termination when listener `stop()` fails.

## 3. Spec Hand-off

- [x] 3.1 Run `openspec validate reject-empty-oidc-subjects-and-refresh-role-cache --strict`.
- [ ] 3.2 After review and passing tests, run `openspec archive reject-empty-oidc-subjects-and-refresh-role-cache`.
