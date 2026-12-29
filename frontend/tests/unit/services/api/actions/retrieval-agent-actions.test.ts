import { describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../mocks/server';
import { getAgentStepResults, pollAgentRun, startAgentRun } from '@/services/api';
import { logUtil } from '@/utils/logger';

const { signal } = new AbortController();
const RESULT_URL = '*/api/retrieval/agent/search/result/q%2F1';

describe('retrieval agent actions', () => {
  it('starts a run with the library and the question', async () => {
    let sent: unknown;
    server.use(http.post('*/api/retrieval/agent/search', async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json({ query_id: 'q1', status: 'pending' }, { status: 202 });
    }));

    expect(await startAgentRun('lib', 'Why?', signal)).toBe('q1');
    expect(sent).toEqual({ document_library_id: 'lib', query: 'Why?' });
  });

  it('tells a pending run from a finished one by the status', async () => {
    const pending = { query_id: 'q/1', status: 'pending', agent_trace: [] };
    server.use(http.get(RESULT_URL, () => HttpResponse.json(pending, { status: 202 }), { once: true }));
    expect(await pollAgentRun('q/1', signal)).toEqual({ done: false, pending });

    server.use(http.get(RESULT_URL, () => HttpResponse.json({ status: 'success' })));
    expect(await pollAgentRun('q/1', signal)).toEqual({ done: true, result: { status: 'success' } });
  });

  it('returns what one step found', async () => {
    const results = [{ source: 'vector', data: [] }];
    server.use(http.get(`${RESULT_URL}/steps/0`, () => HttpResponse.json({ results })));
    expect(await getAgentStepResults('q/1', 0)).toEqual(results);
  });

  it('keeps the error text of the agent out of the browser log', async () => {
    const errorLog = vi.spyOn(logUtil, 'error');
    server.use(http.post('*/api/retrieval/agent/search', () =>
      HttpResponse.json({ errors: [{ code: 'x', message: 'secret question' }] }, { status: 400 })));

    await expect(startAgentRun('lib', 'secret question', signal)).rejects.toThrow();

    expect(errorLog).toHaveBeenCalled();
    expect(JSON.stringify(errorLog.mock.calls.map(([entry]) => entry.data))).not.toContain('secret');
    errorLog.mockRestore();
  });
});
