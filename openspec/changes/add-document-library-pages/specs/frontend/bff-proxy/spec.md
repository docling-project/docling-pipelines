# BFF proxy

## ADDED Requirements

### Requirement: Library, set and agent routes
The BFF SHALL proxy the REST routes for document libraries, document sets, data cards and the two agent routes through the shared proxy function and SHALL pass on the status code of the backend, including 202. It SHALL NOT log questions, reasons, answers or passages.

#### Scenario: Pending agent run
- **WHEN** the backend answers a poll with 202
- **THEN** the browser receives 202 with the same body

#### Scenario: Backend rejects a question
- **WHEN** the backend answers an agent request with an error that contains the question
- **THEN** the browser receives the error and the question is not in the log of the BFF
