import type { Request, Response, Router } from 'express';
import { log4js } from '../../src/utils/logger';
import { forwardRequest } from '../utils/proxy';
import { routeParam } from '../utils/query';

const logger = log4js.getLogger('retrieval-agent.controller');

const BASE_PATH = ['v2', 'retrieval', 'agent', 'search'];

const startAgentRun = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'POST',
    path: BASE_PATH,
    body: req.body,
    fallbackMessage: 'Failed to start an agent run',
    logUpstreamBody: false,
  });
};

const getAgentResult = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'GET',
    path: [...BASE_PATH, 'result', routeParam(req.params.queryId)],
    fallbackMessage: 'Failed to fetch the result of an agent run',
    logUpstreamBody: false,
  });
};

const getAgentStepResult = async (req: Request, res: Response): Promise<void> => {
  await forwardRequest({
    req,
    res,
    logger,
    method: 'GET',
    path: [...BASE_PATH, 'result', routeParam(req.params.queryId), 'steps', routeParam(req.params.stepIndex)],
    fallbackMessage: 'Failed to fetch the result of an agent step',
    logUpstreamBody: false,
  });
};

/**
 * Registers the agent endpoints. The backend serves them outside `/api/v1`.
 * An error body can repeat the question or a passage, so it never reaches the log.
 */
export const routes = (router: Router): void => {
  router.post('/retrieval/agent/search', startAgentRun);
  router.get('/retrieval/agent/search/result/:queryId', getAgentResult);
  router.get('/retrieval/agent/search/result/:queryId/steps/:stepIndex', getAgentStepResult);
};
