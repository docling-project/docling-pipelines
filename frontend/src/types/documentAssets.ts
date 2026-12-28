/** Bodies of the REST routes for document libraries, document sets and data cards. */

export interface DocumentLibrary {
  library_id: string;
  /** Project of the library, or `null` when it was created without one. */
  container_id: string | null;
  name: string;
  description: string | null;
  purpose: string | null;
  original_size: number | null;
  final_size: number | null;
  tags: string[] | null;
  created_by: string | null;
  document_set_ids: string[];
}

export interface DocumentLibraryCreateRequest {
  container_id: string;
  name: string;
  description?: string;
  purpose?: string;
}

/** `null` leaves a value unchanged on the backend, so an empty string clears a text. */
export type DocumentLibraryPatchRequest = Partial<{
  description: string;
  purpose: string;
  tags: string[];
}>;

/** A document set as listed by its library. */
export interface LibraryDocumentSet {
  id: string;
  name: string | null;
  description: string | null;
  documents: { count: number | null } | null;
  tags: string[] | null;
  /** `null` when the backend does not know. */
  propagate_source_acls: boolean | null;
}

export interface DocumentSet {
  id: string;
  name: string;
  description: string | null;
  storage_backend: string;
  database_path: string | null;
  table_name: string | null;
  total_documents: number;
  total_size_bytes: number;
  total_pages: number;
  created_at: string;
  updated_at: string;
  /** Free-form and owned by the user. The UI only reads and writes `tags`. */
  metadata: Record<string, unknown>;
}

export type DocumentSetPatchRequest = Partial<Pick<DocumentSet, 'metadata'> & { description: string }>;

export interface DataCardSource {
  input: string | null;
  name: string | null;
  paths: string[];
}

export interface DataCardEntityTable {
  name: string | null;
  path: string | null;
}

export interface DataCardStore {
  name: string | null;
  path: string | null;
  connection: string | null;
  /** Tables of an entity store. `null` for a vector index, and missing on older cards. */
  entities?: DataCardEntityTable[] | null;
}

export interface DataCardOperator {
  type: string | null;
  node_id: string | null;
  name: string | null;
  sources: DataCardSource[];
  derivative_store: DataCardStore | null;
}

export interface DataCardRun {
  id: string | null;
  executed_at: string | null;
  operators: DataCardOperator[];
}

export interface DataCardJob {
  id: string | null;
  name: string | null;
  runs: DataCardRun[];
}

export interface DataCardFlow {
  details: { id: string | null; name: string | null; jobs: DataCardJob[] };
}

export interface DataCard {
  purpose: string | null;
  summary: string | null;
  curator: { id: string | null; type: string | null } | null;
  language: string | null;
  collection_criteria: string | null;
  propagate_source_acls: boolean | null;
  flows: DataCardFlow[];
}

/** Omitted keys stay unchanged and `null` clears a value. */
export type DataCardPatchRequest = Partial<
  Pick<DataCard, 'purpose' | 'summary' | 'curator' | 'language' | 'collection_criteria'>
>;

export interface DocumentAssetsState {
  names: Record<string, string>;
}
