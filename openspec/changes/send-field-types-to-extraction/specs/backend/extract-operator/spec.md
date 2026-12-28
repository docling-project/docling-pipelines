## ADDED Requirements

### Requirement: Field descriptions and types in LLM extraction prompts
When an LLM provider extracts entities with a schema, the prompt SHALL hold the description and the extraction instructions of each field that has them, nested fields included. For a field with a number, boolean or date type, the prompt SHALL state how to write the value, and this SHALL take precedence over copying the value as it appears. This SHALL apply to every schema format the provider accepts.

#### Scenario: Typed field with a description
- **WHEN** a schema has a field `star_rating` of type `integer` with the description "Number of stars"
- **THEN** the prompt holds the description and asks for a whole number without a unit

#### Scenario: Short form
- **WHEN** a custom schema is `{"total": "float", "vendor": "string"}`
- **THEN** the prompt asks for a plain number for `total` and has no note for `vendor`

#### Scenario: Unknown type
- **WHEN** a field has a type that the provider does not know
- **THEN** extraction runs, and the prompt states no format for the field

#### Scenario: Value missing in the document
- **WHEN** a document does not hold the value of a typed field
- **THEN** the prompt asks the model to keep it null
