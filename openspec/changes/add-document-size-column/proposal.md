# Proposal

## Why

Every document set reports a total size of 0 bytes. The total is the sum of a `size` column, but no operator writes one:
ingest keeps the file size only inside the JSON of the `metadata` column.

## What Changes

- Ingest writes the file size to a `size` column (`int64`). It is null when the source does not report a size.
- The check for empty documents no longer mistakes a null size for a value it can compare.

## Capabilities

### Modified Capabilities

- `backend/ingest-source-operator`: the output table has a `size` column.

## Impact

- Document set totals become correct for documents that are ingested after this change. The column is added to an existing
  set the next time a flow writes to it. Documents that were stored before keep a null size until they are ingested again
  with `force_ingest`.
- Micro-batches are split by file size when a `size` column exists, and by document count otherwise. Until now it was always
  the count, although the reference describes balanced batches. The number of batches stays the same, but one batch can
  hold more documents than `micro_batch_size` when file sizes differ a lot, and the documents are in another order.
- OpenSearch adds the size to the metadata of each document, as its documentation already says.
