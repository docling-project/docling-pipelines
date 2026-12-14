import type { JobRunStatusResponse } from '@/types';
import { JOB_RUN_STATUS, isRunFailureStatus } from '@/constants/jobRunStatus';

const isNonEmptyString = (value: unknown): value is string =>
  typeof value === 'string' && value.trim().length > 0;

/**
 * Returns the run-level error message to show for a job run, or null when there is none.
 * Source order: job_stats.message, then error_logs, then the error of the first node that
 * failed or has failed documents (only for a failed run or a run with failed documents).
 */
export function getRunErrorMessage(executionLogs: JobRunStatusResponse): string | null {
  const jobStats = executionLogs.job_stats;

  if (isNonEmptyString(jobStats?.message)) {
    return jobStats.message;
  }

  const errorLogs = executionLogs.error_logs;
  if (isNonEmptyString(errorLogs)) {
    return errorLogs;
  }
  if (errorLogs !== null && typeof errorLogs === 'object') {
    const serialized = JSON.stringify(errorLogs, null, 2);
    if (serialized !== '{}' && serialized !== '[]') {
      return serialized;
    }
  }

  const runFailed = isRunFailureStatus(jobStats?.status) || (jobStats?.failed_docs ?? 0) > 0;
  if (!runFailed || !jobStats?.node_stats) { return null; }

  for (const nodeStat of Object.values(jobStats.node_stats)) {
    const nodeFailed =
      nodeStat.node_status?.toLowerCase() === JOB_RUN_STATUS.FAILED.toLowerCase() ||
      (typeof nodeStat.failed_docs === 'number' && nodeStat.failed_docs > 0);
    if (nodeFailed && isNonEmptyString(nodeStat.error)) {
      return nodeStat.error;
    }
  }
  return null;
}
