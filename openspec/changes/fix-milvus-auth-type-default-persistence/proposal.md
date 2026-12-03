# Proposal

## Why

The Milvus Authentication accordion shows `Auth Type: standalone` when `provider_config` has no `auth_type`, but the value is only written to the flow after the user edits a credential field or picks an auth type. Editing Host, Port, Database or Secure, or saving the feature mappings, leaves `auth_type` absent from the saved flow. The backend then rejects the flow at run time with `MilvusDB Error: 'auth_type' is required`, although the UI and the documentation both present `standalone` as the default.

## What Changes

- Frontend: the Milvus Host, Port, Database and Secure handlers write the displayed `auth_type` together with the edited key, as the Username, Password, Token and URI handlers already do.
- Frontend: the feature mapping save handler writes the displayed `auth_type` into `provider_config` for Milvus.
- Frontend: nothing is written when the panel mounts, so opening the panel does not mark the flow as modified.
- Backend: a Milvus `provider_config` without `auth_type` resolves to `standalone` in `MilvusConfig`, `MilvusAdapter` and Milvus resource metadata fetching.
- Documentation: the Milvus parameter tables show `auth_type` as optional with default `standalone`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `frontend/properties-panel`: adds a requirement for persisting the default Milvus authentication type.
- `backend/vectordb-operator`: adds a requirement for the Milvus authentication type default.

Both are expressed as ADDED requirements so the change does not overlap with open changes that modify the existing `VectorDB feature mapping and backend configuration` requirement.

## Impact

- Frontend: `VectorDB/VectorDB.tsx` and unit tests.
- Backend: Milvus `config.py`, `adapter.py`, `resource_metadata.py` and unit tests.
- Docs: `docs/reference/OPERATORS.md`, `docs/integrations/milvus/README.md`.
- Compatibility: existing flows that set `auth_type` are unchanged. Flows that omitted it previously failed at run time and now connect as `standalone`.

## Non-goals

- Changing the OpenSearch provider configuration, including its SSL defaults.
- Relaxing validation of explicitly empty or invalid `auth_type` values: `MilvusClient` still rejects them.
- Changing `get_milvus_config()`, which already defaults `auth_type` to `standalone`.
