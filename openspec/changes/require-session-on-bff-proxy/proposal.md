# Proposal

## Why

The FastAPI catch-all BFF proxy route (`/api/{path:path}`) carried no session dependency and relied on `/api/v1/*` being matched earlier by `api_router`. Because Starlette prefers a full (`path + method`) match over a path-only (`Match.PARTIAL`) match, unauthenticated requests to non-v1 `/api/*` BFF endpoints, unknown `/api/v1/*` paths, or existing `/api/v1/*` paths called with an unsupported HTTP method reached `proxy_to_bff` without session or CSRF checks.

## What Changes

- `proxy_to_bff` (`/api/{path:path}`) enforces `Depends(require_session)`, so unauthenticated `/api/*` requests receive `401` (`WWW-Authenticate: Bearer`) and cookie-authenticated mutating requests without `X-Requested-With` receive `403` at the FastAPI edge before any request is forwarded to the BFF.
- `proxy_to_bff` rejects dot-segment or backslash traversal paths with `400` and refuses any `/api/v1` or `/api/v1/*` fallthrough request explicitly, returning `405 Method Not Allowed` (with `Allow`) when another method matches the route path or `404 Not Found` otherwise, never forwarding `/api/v1/*` to `bff_client`.
- The automated route inventory verifies that every `APIRoute` on the FastAPI application outside the explicit public route allowlist enforces a session dependency.

## Impact

- Capabilities: `backend/auth-api`.
- Behavior change: unauthenticated requests to `/api/*` BFF proxy endpoints now fail at FastAPI with `401` (and cookie mutations without `X-Requested-With` fail with `403`, which the SPA already sends); unmatched `/api/v1/*` paths and unsupported `/api/v1/*` methods return `404`/`405` directly from FastAPI even when a BFF client is active.
- No change to versioned REST API request/response DTO schemas.
