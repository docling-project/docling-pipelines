# Spec Delta

## MODIFIED Requirements

### Requirement: Session enforced on all versioned routes
When auth is enabled, every `APIRoute` under `/api/v1/`, `GET /auth/me`, and the `/api/*` BFF proxy route SHALL require a valid session (including the CSRF header rule on cookie-authenticated mutations). Only `GET /`, `GET /health`, `GET /auth/config`, `POST /auth/login`, `POST /auth/logout`, the OIDC `authorize`, `callback`, `providers` and `discovery` routes, the `/ui/*` static SPA routes, and FastAPI's built-in documentation routes (`/api/v1/docs`, `/api/v1/redoc`, `/api/v1/openapi.json`) SHALL be public.

#### Scenario: Unauthenticated call rejected
- **WHEN** any `/api/v1/*` API route or `/api/*` BFF proxy route is called without a cookie or Bearer token
- **THEN** the response is 401 with a `WWW-Authenticate: Bearer` header and no upstream BFF call is made

#### Scenario: Newly added route is covered
- **WHEN** a non-public `APIRoute` is registered anywhere on the application without a session requirement
- **THEN** the automated route-inventory test fails

## ADDED Requirements

### Requirement: BFF proxy isolation for versioned API paths
The `/api/{path:path}` BFF proxy route SHALL reject dot-segment (`.` or `..`) and backslash path traversal segments with 400 and SHALL NOT forward `/api/v1` or `/api/v1/*` requests to the BFF. When an authenticated (or auth-disabled) `/api/v1` or `/api/v1/*` request falls through `api_router`, the API SHALL return 405 with an `Allow` header if another HTTP method is registered for that route path, or 404 otherwise.

#### Scenario: Unsupported method on an existing versioned route
- **WHEN** an authenticated caller sends `PUT /api/v1/projects` while a BFF client is configured
- **THEN** the response is 405 with `Allow: GET, POST` and the request is not forwarded to the BFF

#### Scenario: Unknown versioned path
- **WHEN** an authenticated caller sends `GET /api/v1/does-not-exist` while a BFF client is configured
- **THEN** the response is 404 and the request is not forwarded to the BFF

#### Scenario: Dot-segment path targeting versioned API
- **WHEN** an authenticated caller sends a `/api/*` path containing `.`, `..`, or backslashes (raw or percent-encoded)
- **THEN** the response is 400 and the request is not forwarded to the BFF
