import type { AgentPending, AgentResult } from '@/types';
import { apiClient } from '../client';

const AGENT_URL = '/api/retrieval/agent/search';

/** Starts a run of the agent over one library and returns the ID to poll with. */
export const startAgentRun = async (libraryId: string, query: string, signal: AbortSignal): Promise<string> => {
  const { data } = await apiClient.post<AgentPending>(AGENT_URL, { document_library_id: libraryId, query }, { signal });
  return data.query_id;
};

/** Returns the steps so far while the backend answers 202, and the result once it answers 200. */
export const pollAgentRun = async (
  queryId: string,
  signal: AbortSignal
): Promise<{ done: false; pending: AgentPending } | { done: true; result: AgentResult }> => {
  const response = await apiClient.get<AgentPending | AgentResult>(
    `${AGENT_URL}/result/${encodeURIComponent(queryId)}`,
    { signal }
  );
  return response.status === 202
    ? { done: false, pending: response.data as AgentPending }
    : { done: true, result: response.data as AgentResult };
};

/** Returns what one step of a run found. `stepIndex` is the position of the step in the trace of the run. */
export const getAgentStepResults = async (queryId: string, stepIndex: number): Promise<AgentResult['results']> => {
  const { data } = await apiClient.get<Pick<AgentResult, 'results'>>(
    `${AGENT_URL}/result/${encodeURIComponent(queryId)}/steps/${stepIndex}`
  );
  return data.results;
};
