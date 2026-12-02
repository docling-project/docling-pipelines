## ADDED Requirements

### Requirement: allowed_users is a mandatory feature
The ACL operator's metadata SHALL publish the `allowed_users` feature with the `mandatory` tag, so the flow designer's Output tab and strict `output_features_to_drop` validation treat it as a feature that cannot be dropped from downstream propagation.

#### Scenario: Metadata exposes the mandatory tag
- **WHEN** `ACLOperator.get_metadata()` is read without instantiating the operator
- **THEN** the `allowed_users` feature's `tags` list contains `mandatory`

#### Scenario: Existing feature attributes are preserved
- **WHEN** `ACLOperator.get_metadata()` is read
- **THEN** the `allowed_users` feature keeps type `string`, `available_for_opensearch` true, and `available_for_filter` false

#### Scenario: Output features tab locks the column
- **WHEN** the properties panel lists the output features of an `acl_operator` node
- **THEN** the `allowed_users` checkbox is checked and disabled, as for other mandatory features

#### Scenario: Strict validation rejects an output drop
- **WHEN** an `acl_operator` node is configured with `output_features_to_drop` containing `allowed_users` and the flow is validated or executed
- **THEN** validation fails with a mandatory-feature drop error naming `allowed_users`
