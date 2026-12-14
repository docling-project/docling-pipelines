import { describe, it, expect, vi } from 'vitest';
import { screen, fireEvent } from '@testing-library/react';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { RunFailedBanner } from '@/components/ReadOnlyCanvas/RunFailedBanner';
import { JOB_RUN_STATUS } from '@/constants/jobRunStatus';
import type { JobStats } from '@/types';

const makeStats = (status: string, message: string): JobStats => ({ status, message }) as unknown as JobStats;

describe('RunFailedBanner', () => {
  it.each([
    ['Failed', JOB_RUN_STATUS.FAILED],
    ['CompletedWithErrors', JOB_RUN_STATUS.COMPLETED_WITH_ERRORS],
    ['lower-case failed', 'failed'],
  ])('renders for a %s run with a message', (_label, status) => {
    renderWithProviders(<RunFailedBanner jobStats={makeStats(status, 'Batch 3 timed out')} onView={vi.fn()} />);
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.getByText('Run failed')).toBeInTheDocument();
    expect(
      screen.getByText('This run encountered one or more pipeline-level errors. View the logs for details.')
    ).toBeInTheDocument();
  });

  it.each([
    ['empty message', JOB_RUN_STATUS.FAILED, ''],
    ['whitespace message', JOB_RUN_STATUS.FAILED, '   '],
    ['completed run', JOB_RUN_STATUS.COMPLETED, 'ignored'],
    ['completed with warnings', JOB_RUN_STATUS.COMPLETED_WITH_WARNINGS, 'ignored'],
    ['running run', JOB_RUN_STATUS.RUNNING, 'ignored'],
    ['snake_case status that the backend never sends', 'completed_with_errors', 'ignored'],
  ])('renders nothing for %s', (_label, status, message) => {
    renderWithProviders(<RunFailedBanner jobStats={makeStats(status, message)} onView={vi.fn()} />);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('renders nothing without job stats', () => {
    renderWithProviders(<RunFailedBanner jobStats={undefined} onView={vi.fn()} />);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('calls onView when View is clicked', () => {
    const onView = vi.fn();
    renderWithProviders(<RunFailedBanner jobStats={makeStats(JOB_RUN_STATUS.FAILED, 'boom')} onView={onView} />);
    fireEvent.click(screen.getByRole('button', { name: 'View' }));
    expect(onView).toHaveBeenCalledTimes(1);
  });

  it('does not take keyboard focus on mount', () => {
    renderWithProviders(<RunFailedBanner jobStats={makeStats(JOB_RUN_STATUS.FAILED, 'boom')} onView={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'View' })).not.toHaveFocus();
  });
});
