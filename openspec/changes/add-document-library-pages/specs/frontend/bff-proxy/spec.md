# BFF proxy

## ADDED Requirements

### Requirement: Library, set and agent routes
The BFF SHALL proxy the REST routes for document libraries, document sets, data cards and the three agent routes through the shared proxy function and SHALL pass on the status code of the backend, including 202. The two list routes SHALL pass on `container_id`, the ID of a project. The BFF SHALL NOT log questions, reasons, answers or passages.

#### Scenario: Pending agent run
- **WHEN** the backend answers a poll with 202
- **THEN** the browser receives 202 with the same body

#### Scenario: Result of a step
- **WHEN** the browser requests the result of one step of a run
- **THEN** the backend receives the ID of the run and the position of the step

#### Scenario: Lists of a project
- **WHEN** the browser requests the libraries or sets with a `container_id`
- **THEN** the backend receives the same `container_id` together with the paging parameters

#### Scenario: Backend rejects a question
- **WHEN** the backend answers an agent request with an error that contains the question
- **THEN** the browser receives the error and the question is not in the log of the BFF
