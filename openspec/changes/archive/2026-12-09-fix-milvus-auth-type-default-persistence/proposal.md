# Proposal

## Why

The Milvus Authentication accordion shows `Auth Type: standalone` when `provider_config` has no `auth_type`, but the value is only written to the flow after the user edits a credential field or picks an auth type. Editing Host, Port, Database or Secure, or saving the feature mappings, leaves `auth_type` absent from the saved flow. The backend then rejects the flow at run time with `MilvusDB Error: 'auth_type' is required`, although the UI presents `standalone` as the selected value.

## What Changes

- Frontend: the Milvus Host, Port, Database and Secure handlers write the displayed `auth_type` together with the edited key, as the Username, Password, Token and URI handlers already do.
- Frontend: the feature mapping save handler writes the displayed `auth_type` into `provider_config` for Milvus.
- Frontend: nothing is written when the panel mounts, so opening the panel does not mark the flow as modified.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `frontend/properties-panel`: adds a requirement for persisting the displayed Milvus authentication type.

Expressed as an ADDED requirement so the change does not overlap with open changes that modify the existing `VectorDB feature mapping and backend configuration` requirement.

## Impact

- Frontend: `VectorDB/VectorDB.tsx` and unit tests.
- Compatibility: no backend, schema or documentation change. `auth_type` stays required for the Milvus provider. Existing flows that set `auth_type` are unchanged.

## Non-goals

- Making `auth_type` optional or defaulting it in the backend (`MilvusConfig`, `MilvusAdapter`, `MilvusResourceMetadata`). A missing value must keep failing fast.
- Changing the OpenSearch provider configuration.
- Changing the published provider JSON schema or the Milvus documentation.
