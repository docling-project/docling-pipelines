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

### Requirement: Unusable replies in LLM extraction
When the reply of the model holds no JSON object, or a schema is used and the object holds none of its top-level fields, the LLM provider SHALL ask the model once more. If the second reply is unusable too, the document SHALL be reported as failed. A field whose value is null counts as held. The reply SHALL NOT be written to the log or the error message.

#### Scenario: Only an inner object is returned
- **WHEN** a schema has the fields `total` and `lines`, and the first reply is a single object from the list `lines`
- **THEN** the model is asked once more, and a complete second reply is stored

#### Scenario: Second reply is unusable
- **WHEN** both replies are `{}`
- **THEN** the document is reported as failed

#### Scenario: Document holds none of the values
- **WHEN** the reply holds the requested fields and every value is null
- **THEN** the document succeeds with null values
