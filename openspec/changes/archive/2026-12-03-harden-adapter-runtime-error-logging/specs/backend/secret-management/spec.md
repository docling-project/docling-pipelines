# Spec Delta

## MODIFIED Requirements

### Requirement: Third-party error text is sanitized
Every exception that can carry a secret value SHALL be sanitized before its text reaches a log, a node or job message, run metadata, or a REST response. Configuration-model validation errors SHALL be rendered without input values, and errors from client, HTTP, and database libraries SHALL be reduced to a fixed category and the config key path.

#### Scenario: Validation error on a resolved field
- **WHEN** an adapter configuration model rejects a resolved value, for example an S3 `endpoint_url` that lacks a scheme
- **THEN** the recorded reason names the config key and the constraint and does not contain the value

#### Scenario: Client connection failure
- **WHEN** a connection fails after credentials were resolved from Vault
- **THEN** the reported error and the run metadata do not contain the credential, a derived `user:password` string, or a URL carrying credentials

#### Scenario: Job-level message
- **WHEN** a node fails and the orchestrator stores the error as the job message
- **THEN** the stored message has passed through the sanitizer and contains no secret value

#### Scenario: Google Drive lazy binary fetch fails at runtime
- **WHEN** Google Drive service setup, a metadata lookup, export, or binary download raises a runtime exception
- **THEN** the adapter logs a fixed Google Drive binary-fetch diagnostic without the original exception text, request data, or traceback, even when the exception type is unclassified and the text was not registered with the secret scrubber
- **AND** the adapter retains its `None` fallback and continues to report direct configuration validation failures with the existing field-level diagnostics

#### Scenario: SharePoint ACL token acquisition is rejected
- **WHEN** SharePoint token acquisition returns an OAuth rejection or an unusable response
- **THEN** any propagated authentication failure and adapter diagnostic use an application-owned message and do not copy OAuth `error`, `error_description`, the response body, or credential values
- **AND** the authentication error type and `ACL_AUTHENTICATION_FAILED` code are preserved, and existing permission and connection-check fallbacks are unchanged

#### Scenario: SharePoint ACL token acquisition raises an SDK exception
- **WHEN** the authentication SDK raises during client creation or token acquisition
- **THEN** the propagated authentication error and downstream adapter diagnostics do not contain the original exception text, and formatting its traceback cannot reveal the SDK cause or context
- **AND** the authentication error type and code, and the existing behavior of permission and connection checks, are unchanged
