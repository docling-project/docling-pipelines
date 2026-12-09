# Tasks

## 1. Backend

- [x] 1.1 Add `Depends(require_session)`, traversal segment rejection (`400`), and `/api/v1/*` `404`/`405` isolation (`_raise_for_unmatched_api_v1_request` using `get_route_path`) to `proxy_to_bff` in `src/docpipe/api/main.py`.
- [x] 1.2 Extend `tests/unit/api/auth/test_route_inventory.py` with `PUBLIC_APP_ROUTES` and `collect_app_session_violations` to verify session dependencies across all non-public FastAPI routes.
- [x] 1.3 Add unit regression tests in `tests/unit/api/auth/test_bff_proxy_auth.py` covering unauthenticated `/api/*` and `/api/v1/*` calls, invalid/expired tokens, CSRF checks, `root_path` `405` `Allow` headers, dot-segment/encoded `v1` paths, `HEAD`/`OPTIONS`, and `bff_client is None`.
- [x] 1.4 Update `docs/guides/AUTHENTICATION_AND_AUTHORIZATION_GUIDE.md` to document session and CSRF enforcement on `/api/*` BFF proxy routes and `/api/v1/*` fallthrough isolation.

## 2. Spec hand-off

- [x] 2.1 Run `openspec validate require-session-on-bff-proxy --strict`.
- [ ] 2.2 After review and passing tests, run `openspec archive require-session-on-bff-proxy`.
