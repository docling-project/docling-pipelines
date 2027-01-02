# Design

## A size of 0 is stored as null

After each operator, documents with a size of 0 are removed as empty files. Several sources report 0 when they do not know
the size. Google Drive does so for every native document. Storing that 0 would remove those documents from the flow, so
ingest stores null. A file that is really empty is handled as before, by the operator that reads it.

## The empty-document check accepts null

The check combines "no text" and "size is 0". With a null size the result was null, and the filter drops null rows without
recording them as skipped. A null size now counts as "not 0".

## Alternative

Reading the size from the `metadata` JSON when the total is computed would also cover existing rows. It would tie the
document set storage to the metadata format of ingest, and each storage backend would need its own JSON query.
