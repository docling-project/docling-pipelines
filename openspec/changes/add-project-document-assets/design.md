# Design

## D1: Follow the flow instead of storing a project on the set

The `document_set` operator knows its flow but not the project. Two projects can also write into one set, because a set
is found by its name. A single stored project would be wrong for one of them.

The route reads the flows of the project and asks for the sets whose data card names one of them. The service gets flow
IDs, so the document set code does not depend on projects.

This has two effects:

- When a flow moves to another project, its sets move with it.
- When a flow is deleted, its sets no longer appear in the project. They still exist, stay in their libraries, and are
  in the list without a filter.

A set that a run without a stored flow wrote (CLI, inline flow) belongs to no project.

## D2: Filter in the service

The repositories only page over all assets. The services read all assets, filter, and then page, as `FlowService` does.
