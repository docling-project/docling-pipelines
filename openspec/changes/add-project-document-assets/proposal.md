# Proposal

## Why

A flow belongs to a project. A document set is the output of a flow, and a document library groups document sets. The
UI should show both inside the project, but the REST API only lists all sets and all libraries of the installation.

## What Changes

- **A library has a project.** `container_id` on create, update and in every library response. It is optional, so a
  library that exists today keeps working and can be moved into a project with a PATCH.
- **`container_id` filter** on the library list and on the document set list.
- **A document set has no project of its own.** Its data card already names the flows that wrote it, and each flow has a
  project. The filter follows that link, so sets that exist today show up without a migration.

**Layers affected:** backend only. The UI pages are part of `add-document-library-pages`.

**Affected REST routes:** `GET` and `POST /api/v1/document-libraries`, `GET` and `PATCH
/api/v1/document-libraries/{library_id}`, `GET /api/v1/document-sets`. All changes are additive.

**Affected operators:** none.

**Affected storage adapters:** none. Libraries are stored as documents, so the new field needs no migration.

## Capabilities

### Modified Capabilities

- `backend/document-libraries-api`: the project of a library, and the filter of the list.
- `backend/document-sets-api`: the project filter of the list.

## Non-goals

- **No access control.** Projects organize assets. They do not restrict who can read them.
- **No unique names per project.** Names of sets and libraries stay unique in the installation.
- **No check that the project exists**, as for the `container_id` of a flow.
- **No removal of a library from its project.** A PATCH leaves out null values, as for every other field.
