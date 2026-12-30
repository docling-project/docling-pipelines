# Design

## Context

- `api_router` mounts versioned REST routes under `/api/v1` with `dependencies=[Depends(require_session)]`.
- `proxy_to_bff` registers `/api/{path:path}` for `GET`, `POST`, `PUT`, `PATCH`, and `DELETE` after `api_router` to forward SPA BFF endpoints (`/api/projects`, `/api/flows`, etc.) to the Node/Express sidecar.
- Starlette's router selects a later `Match.FULL` route over an earlier `Match.PARTIAL` route, causing unsupported methods or unknown paths under `/api/v1/*` to fall through into `proxy_to_bff`.

## Decisions

### D1: Enforce `require_session` on `proxy_to_bff`
Attach `dependencies=[Depends(require_session)]` directly to `@app.api_route("/api/{path:path}", ...)`. This reuses the existing Bearer/cookie JWT validation, `X-Requested-With` CSRF enforcement on cookie-authenticated mutations, and `DOCPIPE_AUTH_ENABLED=false` local-principal bypass without duplicating auth logic.

### D2: Reject traversal segments and handle `/api/v1` fallthrough in-process
Before consulting `request.app.state.bff_client`, URL-decode `path` once and reject any raw or decoded `.` / `..` segment or backslash with `400` so `httpx` URL normalization cannot collapse traversal segments onto `/api/v1/*`. When the leading segment is `v1`, match `starlette.routing.get_route_path(request.scope)` against `context.path_regex` across `iter_route_contexts(request.app.routes)` (excluding `proxy_to_bff`): return `405` with the sorted `Allow` header if any method-bearing route matches the path, or `404` otherwise. Alternative considered: registering a separate `/api/v1/{path:path}` `APIRoute`; rejected because a catch-all under `/api/v1/` still achieves `Match.FULL` over `Match.PARTIAL` (so it would still need to compute `405` vs `404`) and would pollute OpenAPI and the `/api/v1/` permission matrix.

### D3: Full-application session inventory check
Extend `tests/unit/api/auth/test_route_inventory.py` with `PUBLIC_APP_ROUTES` and `collect_app_session_violations` (walking `dependant.dependencies` transitively) so any future `APIRoute` registered outside `/api/v1/` without a session dependency fails CI unless explicitly added to the reviewed public allowlist.
