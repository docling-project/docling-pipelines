# backend/auth-api Specification Delta

## ADDED Requirements

### Requirement: Auth settings cache tracks YAML role mapping changes
`get_auth_settings()` SHALL cache the `AuthSettings` snapshot keyed on both the authentication environment variables and the file metadata (`path`, `mtime_ns`, `size`) of `docling-pipelines-config.yaml` (or `DOCPIPE_CONFIG_PATH`), so updates to `auth.role_mapping` in the YAML configuration file take effect on subsequent calls without requiring an environment variable change or process restart.

#### Scenario: YAML role mapping update invalidates cached settings
- **WHEN** `auth.role_mapping` in `docling-pipelines-config.yaml` is modified between two `get_auth_settings()` calls while authentication environment variables remain unchanged
- **THEN** the second call returns an updated `AuthSettings` snapshot reflecting the new `role_mapping`

### Requirement: Lifespan resets auth state on startup failure
When an application startup step fails after authentication state is initialized during FastAPI lifespan entry, the lifespan teardown SHALL reset module-level authentication state and terminate any sidecar or client resources started earlier in lifespan entry.

#### Scenario: Startup failure resets auth globals and cleans up started sidecar
- **WHEN** lifespan startup fails after initializing authentication globals or starting the BFF sidecar
- **THEN** module-level authentication globals are reset to their uninitialized state and any started BFF sidecar process is terminated

## MODIFIED Requirements

### Requirement: Login
`POST /auth/login` SHALL validate credentials through the configured authenticators, and on success SHALL set the session cookie and return the authenticated `user` and `roles`. It SHALL omit `access_token` from the JSON response body for browser requests (when `X-Requested-With` is present), returning `access_token` only to non-browser clients. Invalid credentials SHALL return 401 with a generic "Invalid credentials" message that does not reveal whether the username exists. If an authenticator returns a `User` whose `username` is empty or whitespace-only, `POST /auth/login` SHALL treat it as an upstream authentication service fault, return 502 without setting a session cookie, and SHALL NOT record a failed login attempt toward throttling or lockout.

#### Scenario: Browser login omits access_token from JSON body
- **WHEN** valid credentials are posted to `/auth/login` with `X-Requested-With` present
- **THEN** the response is 200 with `user` (including `roles`) and a `Set-Cookie` header, and the JSON body omits `access_token`

#### Scenario: Non-browser login returns access_token and user
- **WHEN** valid credentials are posted to `/auth/login` without `X-Requested-With`
- **THEN** the response is 200 with `access_token` and `user` (including `roles`), and a `Set-Cookie` header for the session

#### Scenario: Wrong password
- **WHEN** an invalid password is posted
- **THEN** the response is 401 with "Invalid credentials" and no cookie

#### Scenario: No login method configured
- **WHEN** no LDAP configuration and no bootstrap administrator are configured
- **THEN** `POST /auth/login` returns 503 and `GET /auth/config` reports no credential login

#### Scenario: Authenticator returns blank username
- **WHEN** a configured authenticator returns a `User` with an empty or whitespace-only `username`
- **THEN** `POST /auth/login` returns 502 with no `Set-Cookie` header and does not increment the failed-login counter

### Requirement: Provider-prefixed canonical identities
Authenticated principals SHALL use provider-prefixed canonical usernames (`ldap:<uid>`, `oidc:<provider>:<sub>`, `bootstrap:<username>`) in the JWT, `ActorContext`, ownership fields (`created_by`, `modified_by`, `user_id`), and `GET /auth/me` so identities cannot collide across providers. When an OIDC provider falls back to an `email` claim for the subject identifier, the callback SHALL require `email_verified` to be `true` and reject unverified emails. When an OIDC token or userinfo document yields no non-empty subject identifier (`sub`, `preferred_username` when allowed by the provider, or verified `email`), authentication SHALL be rejected with 502 and no session cookie SHALL be issued. Session token issuance, verification, and session dependencies SHALL reject payloads whose `username` claim is missing, non-string, or blank.

#### Scenario: Provider prefix prevents cross-provider collision
- **WHEN** user `alice` authenticates via LDAP and another `alice` via bootstrap
- **THEN** their canonical usernames are `ldap:alice` and `bootstrap:alice` respectively

#### Scenario: OIDC email fallback requires email_verified
- **WHEN** an OIDC token relies on the `email` claim as identifier and `email_verified` is not `true`
- **THEN** authentication is rejected with 401 and no session cookie is set

#### Scenario: OIDC identity without a resolvable subject claim
- **WHEN** an OIDC token or userinfo response provides no non-empty `sub`, allowed `preferred_username`, or verified `email`
- **THEN** authentication is rejected with 502 and no session cookie is set

#### Scenario: Session token without a non-empty string username rejected
- **WHEN** a session token payload lacks a non-empty string `username` claim
- **THEN** token verification and session dependencies reject the credential
