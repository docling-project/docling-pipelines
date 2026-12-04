# Proposal: Standardize Pydantic configuration error messages

## Why

Operator and provider configuration errors use inconsistent wording, and some handlers expose rejected input when they stringify a Pydantic `ValidationError`. Users should be able to identify and fix invalid fields without seeing raw configuration values.

## What Changes

- Share one formatter across configuration validation and the existing exception sanitizer.
- Remove raw URL and credential environment-reference text from the Web source and Weaviate validators, respectively.
- Use the existing sanitizer for unexpected exceptions during operator construction or `validate()` in flow validation.
- Prevent direct configuration `ValidationError`s from being printed raw in Box and Google Drive lazy fetch, Docling OCR setup, ACL adapter construction, and SharePoint ACL request setup.

Generic runtime SDK failures, exception-chain policy, warning collection, and API response schemas are out of scope.

## Capabilities

### Modified Capabilities

- `backend/operators-api`: consistent configuration-error messages at the validation and local configuration-error boundaries named in the spec.

## Impact

Error wording changes to identify fields consistently. No new dependencies or configuration options are required. The Weaviate change's spec reflects its new field-only credential-reference messages.
