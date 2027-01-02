# Tasks

- [x] 1.1 [backend] Write the `size` column in ingest and declare it in the operator metadata. Verify: unit tests for a known size, for 0, and for a run in which no size is known.
- [x] 1.2 [backend] Accept a null size in the check for empty documents. Verify: a unit test with a null size, an empty text and a size of 0.
- [x] 1.3 [backend] Add the column to the ingest README and the operator reference.
- [x] 1.4 [backend] Run a flow into a new set and into a set from before this change. Verify: the total equals the size of the files on disk.
