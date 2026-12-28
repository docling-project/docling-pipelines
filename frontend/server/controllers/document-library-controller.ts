import type { Request, Response, Router } from 'express';
import { log4js } from '../../src/utils/logger';
import { forwardRequest } from '../utils/proxy';
import { queryString, routeParam } from '../utils/query';

const logger = log4js.getLogger('document-library.controller');

const BASE_PATH = ['api', 'v1', 'document-libraries'];

const getDocumentLibraries = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'GET',
    path: BASE_PATH,
    query: {
      container_id: queryString(req.query.container_id),
      limit: queryString(req.query.limit),
      offset: queryString(req.query.offset),
    },
    fallbackMessage: 'Failed to list document libraries',
  });
};

const createDocumentLibrary = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'POST',
    path: BASE_PATH,
    body: req.body,
    fallbackMessage: 'Failed to create document library',
  });
};

const getDocumentLibrary = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'GET',
    path: [...BASE_PATH, routeParam(req.params.libraryId)],
    fallbackMessage: 'Failed to fetch document library',
  });
};

const patchDocumentLibrary = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'PATCH',
    path: [...BASE_PATH, routeParam(req.params.libraryId)],
    body: req.body,
    fallbackMessage: 'Failed to update document library',
  });
};

const getLibraryDocumentSets = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'GET',
    path: [...BASE_PATH, routeParam(req.params.libraryId), 'document-sets'],
    fallbackMessage: 'Failed to list the document sets of a library',
  });
};

const addLibraryDocumentSets = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'PUT',
    path: [...BASE_PATH, routeParam(req.params.libraryId), 'document-sets'],
    query: { document_sets_ids: queryString(req.query.document_sets_ids) },
    fallbackMessage: 'Failed to add document sets to a library',
  });
};

const removeLibraryDocumentSets = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'DELETE',
    path: [...BASE_PATH, routeParam(req.params.libraryId), 'document-sets'],
    query: { document_sets_ids: queryString(req.query.document_sets_ids) },
    fallbackMessage: 'Failed to remove document sets from a library',
  });
};

/** Registers the document library endpoints. */
export const routes = (router: Router): void => {
  router.get('/document-libraries', getDocumentLibraries);
  router.post('/document-libraries', createDocumentLibrary);
  router.get('/document-libraries/:libraryId', getDocumentLibrary);
  router.patch('/document-libraries/:libraryId', patchDocumentLibrary);
  router.get('/document-libraries/:libraryId/document-sets', getLibraryDocumentSets);
  router.put('/document-libraries/:libraryId/document-sets', addLibraryDocumentSets);
  router.delete('/document-libraries/:libraryId/document-sets', removeLibraryDocumentSets);
};
