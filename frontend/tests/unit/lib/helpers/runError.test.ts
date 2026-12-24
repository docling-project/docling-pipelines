import { describe, it, expect } from 'vitest';
import { getRunErrorMessage } from '@/lib/helpers';
import { JOB_RUN_STATUS, isRunFailureStatus } from '@/constants/jobRunStatus';
import type { JobRunStatusResponse } from '@/types';

type NodeStatPatch = Record<string, unknown>;

function makeLogs(
  status: string,
  options: { message?: string; failedDocs?: number; nodes?: NodeStatPatch[]; errorLogs?: unknown } = {}
): JobRunStatusResponse {
  const node_stats: Record<string, unknown> = {};
  (options.nodes ?? []).forEach((node, idx) => { node_stats[`n${idx}`] = { name: `Node ${idx}`, ...node }; });
  return {
    node_sequence: [],
    node_metadata: [],
    flow_snapshot: null,
    error_logs: options.errorLogs,
    job_stats: { status, message: options.message ?? '', failed_docs: options.failedDocs ?? 0, node_stats },
  } as unknown as JobRunStatusResponse;
}

describe('isRunFailureStatus', () => {
  it.each([
    [JOB_RUN_STATUS.FAILED, true],
    [JOB_RUN_STATUS.COMPLETED_WITH_ERRORS, true],
    ['failed', true],
    ['completedwitherrors', true],
    [JOB_RUN_STATUS.COMPLETED, false],
    [JOB_RUN_STATUS.COMPLETED_WITH_WARNINGS, false],
    ['completed_with_errors', false],
    ['', false],
    [undefined, false],
    [null, false],
  ])('%s -> %s', (status, expected) => {
    expect(isRunFailureStatus(status)).toBe(expected);
  });
});

describe('getRunErrorMessage', () => {
  it('prefers job_stats.message', () => {
    const logs = makeLogs(JOB_RUN_STATUS.FAILED, { message: 'run message', errorLogs: 'other' });
    expect(getRunErrorMessage(logs)).toBe('run message');
  });

  it('ignores a whitespace-only message', () => {
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.FAILED, { message: '  ', errorLogs: 'from error_logs' })))
      .toBe('from error_logs');
  });

  it('uses a string error_logs', () => {
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.FAILED, { errorLogs: 'crash' }))).toBe('crash');
  });

  it('serialises an object error_logs and skips empty ones', () => {
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.FAILED, { errorLogs: { a: 1 } }))).toBe('{\n  "a": 1\n}');
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.FAILED, { errorLogs: {} }))).toBeNull();
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.FAILED, { errorLogs: [] }))).toBeNull();
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.FAILED, { errorLogs: '   ' }))).toBeNull();
  });

  it.each([JOB_RUN_STATUS.FAILED, JOB_RUN_STATUS.COMPLETED_WITH_ERRORS])(
    'falls back to the error of a failed node when the run status is %s',
    (status) => {
      const logs = makeLogs(status, { nodes: [
        { node_status: 'Completed', error: 'not this one' },
        { node_status: 'Failed', error: 'embedding failed' },
      ] });
      expect(getRunErrorMessage(logs)).toBe('embedding failed');
    }
  );

  it('uses a node with failed documents, even when the run is not in a failure status', () => {
    const logs = makeLogs(JOB_RUN_STATUS.COMPLETED, {
      failedDocs: 1,
      nodes: [{ node_status: 'CompletedWithErrors', failed_docs: 1, error: '1 document failed' }],
    });
    expect(getRunErrorMessage(logs)).toBe('1 document failed');
  });

  it('does not use a node error when the run did not fail and has no failed documents', () => {
    const logs = makeLogs(JOB_RUN_STATUS.COMPLETED, { nodes: [{ node_status: 'Failed', error: 'stale' }] });
    expect(getRunErrorMessage(logs)).toBeNull();
  });

  it('skips failed nodes without an error text', () => {
    const logs = makeLogs(JOB_RUN_STATUS.FAILED, { nodes: [
      { node_status: 'Failed', error: '' },
      { node_status: 'Failed', error: 'second node error' },
    ] });
    expect(getRunErrorMessage(logs)).toBe('second node error');
  });

  it('returns null when there is nothing to show', () => {
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.FAILED))).toBeNull();
    expect(getRunErrorMessage(makeLogs(JOB_RUN_STATUS.COMPLETED_WITH_ERRORS))).toBeNull();
  });
});
