## ADDED Requirements

### Requirement: allowed_users is a mandatory feature
The ACL operator's metadata SHALL publish the `allowed_users` feature with the `mandatory` tag, so the flow designer, feature propagation, and drop/rename validation treat it as non-removable and non-renamable.

#### Scenario: Metadata exposes the mandatory tag
- **WHEN** `ACLOperator.get_metadata()` is read without instantiating the operator
- **THEN** the `allowed_users` feature's `tags` list contains `mandatory`

#### Scenario: Existing feature attributes are preserved
- **WHEN** `ACLOperator.get_metadata()` is read
- **THEN** the `allowed_users` feature keeps type `string`, `available_for_opensearch` true, and `available_for_filter` false

#### Scenario: Output features tab locks the column
- **WHEN** the properties panel lists the output features of an `acl_operator` node
- **THEN** the `allowed_users` checkbox is checked and disabled, as for other mandatory features

#### Scenario: Downstream drop is rejected
- **WHEN** a downstream operator is configured to drop `allowed_users`
- **THEN** flow validation reports a mandatory-feature drop error naming `allowed_users`
