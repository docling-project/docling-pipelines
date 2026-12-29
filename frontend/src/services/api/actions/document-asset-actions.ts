/**
 * Calls to the BFF routes for document libraries, document sets and data cards.
 * The interceptors of `apiClient` log every request and failure, so nothing is logged here.
 */

import type {
  DataCard,
  DataCardPatchRequest,
  DocumentLibrary,
  DocumentLibraryCreateRequest,
  DocumentLibraryPatchRequest,
  DocumentSet,
  DocumentSetPatchRequest,
  LibraryDocumentSet,
} from '@/types';
import { apiClient } from '../client';

const LIBRARIES_URL = '/api/document-libraries';
const SETS_URL = '/api/document-sets';

/** Largest page that both list routes accept. */
const PAGE_SIZE = 100;

/** The API takes the IDs as one query value of at most 500 characters, which is 13 UUIDs with commas. */
const MAX_IDS_PER_REQUEST = 13;

const libraryUrl = (libraryId: string): string => `${LIBRARIES_URL}/${encodeURIComponent(libraryId)}`;
const setUrl = (documentSetId: string): string => `${SETS_URL}/${encodeURIComponent(documentSetId)}`;

/** The list routes do not return a usable total, so pages are read until one is not full. */
async function fetchAllPages<T>(fetchPage: (offset: number) => Promise<T[]>): Promise<T[]> {
  const items: T[] = [];
  for (;;) {
    const page = await fetchPage(items.length);
    items.push(...page);
    if (page.length < PAGE_SIZE) { return items; }
  }
}

export const getProjectDocumentLibraries = (projectId: string): Promise<DocumentLibrary[]> =>
  fetchAllPages(async (offset) => {
    const { data } = await apiClient.get<DocumentLibrary[]>(LIBRARIES_URL, {
      params: { container_id: projectId, limit: PAGE_SIZE, offset },
    });
    return data;
  });

export const getDocumentLibrary = async (libraryId: string): Promise<DocumentLibrary> =>
  (await apiClient.get<DocumentLibrary>(libraryUrl(libraryId))).data;

export const createDocumentLibrary = async (body: DocumentLibraryCreateRequest): Promise<DocumentLibrary> =>
  (await apiClient.post<DocumentLibrary>(LIBRARIES_URL, body)).data;

export const patchDocumentLibrary = async (
  libraryId: string,
  body: DocumentLibraryPatchRequest
): Promise<DocumentLibrary> => (await apiClient.patch<DocumentLibrary>(libraryUrl(libraryId), body)).data;

export const getLibraryDocumentSets = async (libraryId: string): Promise<LibraryDocumentSet[]> => {
  const { data } = await apiClient.get<{ document_sets: LibraryDocumentSet[] }>(`${libraryUrl(libraryId)}/document-sets`);
  return data.document_sets;
};

async function changeLibrarySets(method: 'PUT' | 'DELETE', libraryId: string, documentSetIds: string[]): Promise<void> {
  for (let start = 0; start < documentSetIds.length; start += MAX_IDS_PER_REQUEST) {
    const ids = documentSetIds.slice(start, start + MAX_IDS_PER_REQUEST);
    await apiClient.request({
      method,
      url: `${libraryUrl(libraryId)}/document-sets`,
      params: { document_sets_ids: ids.join(',') },
    });
  }
}

export const addSetsToLibrary = (libraryId: string, documentSetIds: string[]): Promise<void> =>
  changeLibrarySets('PUT', libraryId, documentSetIds);

export const removeSetsFromLibrary = (libraryId: string, documentSetIds: string[]): Promise<void> =>
  changeLibrarySets('DELETE', libraryId, documentSetIds);

/** Document sets that a flow of the project wrote. */
export const getProjectDocumentSets = (projectId: string): Promise<DocumentSet[]> =>
  fetchAllPages(async (offset) => {
    const { data } = await apiClient.get<{ items: DocumentSet[] }>(SETS_URL, {
      params: { container_id: projectId, limit: PAGE_SIZE, offset },
    });
    return data.items;
  });

export const getDocumentSet = async (documentSetId: string): Promise<DocumentSet> =>
  (await apiClient.get<DocumentSet>(setUrl(documentSetId))).data;

export const patchDocumentSet = async (documentSetId: string, body: DocumentSetPatchRequest): Promise<DocumentSet> =>
  (await apiClient.patch<DocumentSet>(setUrl(documentSetId), body)).data;

/** The API replaces the metadata as a whole, so the other entries are read again right before the change. */
export const updateDocumentSetTags = async (documentSetId: string, tags: string[]): Promise<DocumentSet> => {
  const { metadata } = await getDocumentSet(documentSetId);
  return patchDocumentSet(documentSetId, { metadata: { ...metadata, tags } });
};

export const getDataCard = async (documentSetId: string): Promise<DataCard> =>
  (await apiClient.get<DataCard>(`${setUrl(documentSetId)}/data-card`)).data;

export const patchDataCard = async (documentSetId: string, body: DataCardPatchRequest): Promise<DataCard> =>
  (await apiClient.patch<DataCard>(`${setUrl(documentSetId)}/data-card`, body)).data;
