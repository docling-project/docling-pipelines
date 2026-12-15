## Context

Docling Pipelines forwards `trust_env` through the SDK's `AdditionalConfig`. In `weaviate-client` 4.25.1, the SDK (not the adapter) passes that value to OIDC discovery and token clients and checks the server version before the optional startup checks.

## Decisions

- Preserve the canonical transport trust requirement and its unaffected scenarios; replace only the stale OIDC scenario in the delta.
- Link to the pinned SDK source for the server version check and OIDC handling. Leave runtime configuration and connection construction unchanged.
