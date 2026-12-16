# backend/acl-operator Specification

## Purpose

The ACL operator adds effective document permissions so downstream nodes can enforce access control. For nonempty input, it reads a PyArrow table with `id`, `path`, `source_id`, and `metadata` columns; the first row's `metadata` identifies the source provider. For documents whose permissions are retrieved, the output preserves the input columns and supplies `allowed_users` as a list of user identities. Transform metadata reports document counts, failures, skips, and node status.

## Requirements

### Requirement: allowed_users is a mandatory feature
The ACL operator's metadata SHALL publish the `allowed_users` feature with the `mandatory` tag. The flow designer's Output tab SHALL lock the feature, and feature enrichment, validation, and execution SHALL reject attempts to drop it from downstream propagation via `output_features_to_drop`.

#### Scenario: Metadata adds the tag without changing other attributes
- **WHEN** `ACLOperator.get_metadata()` is read without instantiating the operator
- **THEN** `allowed_users` has the `mandatory` tag and retains type `string`, `available_for_opensearch` true, and `available_for_filter` false

#### Scenario: Output features tab locks the column
- **WHEN** the properties panel lists the output features of an `acl_operator` node
- **THEN** the `allowed_users` checkbox is checked and disabled, as for other mandatory features

#### Scenario: Validation and execution reject an output drop
- **WHEN** an `acl_operator` node is configured with `output_features_to_drop` containing `allowed_users` and the flow is validated or executed
- **THEN** it fails with a `MANDATORY_FEATURES_DROPPED` error naming `allowed_users`

#### Scenario: Feature enrichment rejects an output drop
- **WHEN** a flow with `allowed_users` in `output_features_to_drop` on an `acl_operator` node is submitted for feature enrichment
- **THEN** the response is HTTP 400 with a `MANDATORY_FEATURES_DROPPED` error naming `allowed_users`
