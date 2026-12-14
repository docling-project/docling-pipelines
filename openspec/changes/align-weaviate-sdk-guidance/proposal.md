## Why

The Weaviate transport trust spec describes the OIDC session behavior of an older SDK. The pinned SDK forwards the environment trust setting to OIDC HTTP sessions, so the spec and user guidance must agree.

## What Changes

- Update the OIDC environment trust scenario to match the pinned SDK.
- Cite the SDK for OIDC environment trust and its minimum supported Weaviate server version.

## Capabilities

### Modified Capabilities

- `backend/vectordb-weaviate`: Document how the pinned SDK uses `trust_env` for OIDC HTTP sessions without changing the provider's connection behavior.

## Impact

Weaviate operator documentation and generated configuration help. No runtime, dependency, or compatibility changes.
