import { pollAgentRun, startAgentRun } from '@/services/api';
import type { AgentResult, AgentStep } from '@/types';
import { getApiError } from '@/utils';

const POLL_INTERVAL_MS = 1000;
const MAX_LOST_POLLS = 5;

interface AgentRunOptions {
  libraryId: string;
  question: string;
  signal: AbortSignal;
  /** Called after every poll with all steps so far. */
  onSteps: (steps: AgentStep[]) => void;
}

/** The poll for a result found no run. The backend keeps results only for a while. */
export class ResultExpiredError extends Error {}

/** Waits, or rejects as soon as the signal is aborted. */
const wait = (signal: AbortSignal): Promise<void> =>
  new Promise((resolve, reject) => {
    const abort = (): void => {
      clearTimeout(timer);
      reject(new DOMException('Stopped', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', abort);
      resolve();
    }, POLL_INTERVAL_MS);
    signal.addEventListener('abort', abort, { once: true });
    if (signal.aborted) { abort(); }
  });

/** Sends one question and polls until the run ends. Rejects when a request fails or the signal is aborted. */
export async function runAgent({ libraryId, question, signal, onSteps }: AgentRunOptions): Promise<AgentResult> {
  const queryId = await startAgentRun(libraryId, question, signal);
  let lostPolls = 0;

  for (;;) {
    try {
      const poll = await pollAgentRun(queryId, signal);
      signal.throwIfAborted();
      if (poll.done) { return poll.result; }
      lostPolls = 0;
      onSteps(poll.pending.agent_trace ?? []);
    } catch (error) {
      const { status } = getApiError(error);
      if (status === 404) { throw new ResultExpiredError(); }
      lostPolls += 1;
      // Without a status the connection was lost for a moment, while the run goes on.
      if (signal.aborted || status !== undefined || lostPolls >= MAX_LOST_POLLS) { throw error; }
    }
    await wait(signal);
  }
}
