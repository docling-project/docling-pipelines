import type { Request, Response, Router } from 'express';
import { log4js } from '../../src/utils/logger';
import { forwardRequest } from '../utils/proxy';
import { queryString, routeParam } from '../utils/query';

const logger = log4js.getLogger('document-set.controller');

const BASE_PATH = ['api', 'v1', 'document-sets'];

const getDocumentSets = async (req: Request, res: Response): Promise<void> => {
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
    fallbackMessage: 'Failed to list document sets',
  });
};

const getDocumentSet = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'GET',
    path: [...BASE_PATH, routeParam(req.params.documentSetId)],
    fallbackMessage: 'Failed to fetch document set',
  });
};

const patchDocumentSet = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'PATCH',
    path: [...BASE_PATH, routeParam(req.params.documentSetId)],
    body: req.body,
    fallbackMessage: 'Failed to update document set',
  });
};

const getDataCard = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'GET',
    path: [...BASE_PATH, routeParam(req.params.documentSetId), 'data-card'],
    fallbackMessage: 'Failed to fetch data card',
  });
};

const patchDataCard = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'PATCH',
    path: [...BASE_PATH, routeParam(req.params.documentSetId), 'data-card'],
    body: req.body,
    fallbackMessage: 'Failed to update data card',
  });
};

/** Registers the document set and data card endpoints. */
export const routes = (router: Router): void => {
  router.get('/document-sets', getDocumentSets);
  router.get('/document-sets/:documentSetId', getDocumentSet);
  router.patch('/document-sets/:documentSetId', patchDocumentSet);
  router.get('/document-sets/:documentSetId/data-card', getDataCard);
  router.patch('/document-sets/:documentSetId/data-card', patchDataCard);
};
