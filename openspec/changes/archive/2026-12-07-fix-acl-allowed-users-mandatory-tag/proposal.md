# Proposal

## Why

The flow designer lets users drop `allowed_users`, removing ACL data from downstream nodes (#813).

## What Changes

Mark `allowed_users` as `mandatory` so the existing Output tab locks it and output-drop checks reject its removal.

## Non-goals

Saved-flow migration, rename validation, and changes to SQL filter protection are out of scope.

## Capabilities

### New Capabilities
- `backend/acl-operator`: Mandatory ACL output metadata.

## Impact

Existing flows that drop `allowed_users` fail enrichment, validation, and execution until the drop is removed.
