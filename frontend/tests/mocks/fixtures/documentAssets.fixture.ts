import type { DataCard, DocumentLibrary, DocumentSet, LibraryDocumentSet } from '@/types';

export const libraryFixture = (overrides: Partial<DocumentLibrary> = {}): DocumentLibrary => ({
  library_id: 'lib-1',
  container_id: 'p1',
  name: 'wind_farm',
  description: null,
  purpose: null,
  original_size: null,
  final_size: null,
  tags: null,
  created_by: 'dana',
  document_set_ids: [],
  ...overrides,
});

export const documentSetFixture = (overrides: Partial<DocumentSet> = {}): DocumentSet => ({
  id: 'set-1',
  name: 'logs',
  description: null,
  storage_backend: 'duckdb',
  database_path: null,
  table_name: 'logs',
  total_documents: 4,
  total_size_bytes: 1024,
  total_pages: 9,
  created_at: '2026-11-03T08:12:00Z',
  updated_at: '2026-12-12T15:40:00Z',
  metadata: {},
  ...overrides,
});

export const librarySetFixture = (overrides: Partial<LibraryDocumentSet> = {}): LibraryDocumentSet => ({
  id: 'set-1',
  name: 'logs',
  description: null,
  documents: { count: 4 },
  tags: null,
  propagate_source_acls: null,
  ...overrides,
});

export const dataCardFixture = (overrides: Partial<DataCard> = {}): DataCard => ({
  purpose: null,
  summary: null,
  curator: null,
  language: null,
  collection_criteria: null,
  propagate_source_acls: null,
  flows: [],
  ...overrides,
});
