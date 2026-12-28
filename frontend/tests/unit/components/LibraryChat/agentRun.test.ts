import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ResultExpiredError, runAgent } from '@/components/LibraryChat/agentRun';

const api = vi.hoisted(() => ({ startAgentRun: vi.fn(), pollAgentRun: vi.fn() }));
vi.mock('@/services/api', () => api);

const PENDING = { done: false, pending: { query_id: 'q', status: 'pending' } };
const DONE = { done: true, result: { status: 'success' } };
const lost = (): Error => new Error('Network Error');

describe('runAgent', () => {
  let controller: AbortController;
  const onSteps = vi.fn();
  const start = (): ReturnType<typeof runAgent> =>
    runAgent({ libraryId: 'lib', question: 'Why?', signal: controller.signal, onSteps });

  beforeEach(() => {
    vi.useFakeTimers();
    controller = new AbortController();
    api.startAgentRun.mockResolvedValue('q');
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.resetAllMocks();
  });

  it('polls once a second until the run is done', async () => {
    api.pollAgentRun.mockResolvedValueOnce(PENDING).mockResolvedValueOnce(PENDING).mockResolvedValue(DONE);
    const run = start();
    await vi.advanceTimersByTimeAsync(900);
    expect(api.pollAgentRun).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1100);
    expect(await run).toEqual({ status: 'success' });
    expect(api.pollAgentRun).toHaveBeenCalledTimes(3);
    expect(onSteps).toHaveBeenCalledTimes(2);
  });

  it('stops polling as soon as it is aborted', async () => {
    api.pollAgentRun.mockResolvedValue(PENDING);
    const run = start();
    const rejected = expect(run).rejects.toThrow('Stopped');
    await vi.advanceTimersByTimeAsync(500);
    controller.abort();
    await rejected;
    await vi.advanceTimersByTimeAsync(5000);
    expect(api.pollAgentRun).toHaveBeenCalledTimes(1);
  });

  it('survives a short loss of the connection but not a long one', async () => {
    api.pollAgentRun.mockRejectedValueOnce(lost()).mockResolvedValueOnce(DONE);
    const run = start();
    await vi.advanceTimersByTimeAsync(1000);
    expect(await run).toEqual({ status: 'success' });

    api.pollAgentRun.mockRejectedValue(lost());
    const failed = expect(start()).rejects.toThrow('Network Error');
    await vi.advanceTimersByTimeAsync(10000);
    await failed;
  });

  it('reports an expired result', async () => {
    api.pollAgentRun.mockRejectedValue({ response: { status: 404 } });
    await expect(start()).rejects.toBeInstanceOf(ResultExpiredError);
  });
});
