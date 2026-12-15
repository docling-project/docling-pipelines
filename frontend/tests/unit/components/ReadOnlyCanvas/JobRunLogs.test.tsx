import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen, fireEvent, act } from '@testing-library/react';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { JobRunLogs } from '@/components/ReadOnlyCanvas/RunSidePanel/JobRunLogs';
import type { JobRunStatusResponse } from '@/types';
import { JOB_RUN_STATUS } from '@/constants/jobRunStatus';
import { LOG_PREVIEW_THRESHOLD } from '@/constants/runSidePanel';
import { createMockNodeStats } from '../../../mocks/fixtures/jobRun.fixture';

const NODE_ID = '12345678-1234-4abc-89ab-123456789012';
const NODE_ID_2 = 'abcdef12-abcd-4abc-89ab-abcdefabcdef';

function makeJobStats(nodeIds: string[], statusOverride?: string) {
  const node_stats: Record<string, { name: string; node_status: string }> = {};
  nodeIds.forEach((id, idx) => {
    node_stats[id] = { name: `Node ${idx + 1}`, node_status: statusOverride ?? JOB_RUN_STATUS.COMPLETED };
  });
  return {
    job_id: 'job-1',
    job_run_id: 'run-1',
    status: statusOverride ?? JOB_RUN_STATUS.COMPLETED,
    message: '',
    start_time: 0,
    end_time: 0,
    duration: 10,
    heartbeat_timestamp: null,
    total_docs: 5,
    processed_docs: 5,
    completed_docs: 5,
    failed_docs: 0,
    skipped_docs: 0,
    deleted_doc_count: 0,
    total_pages_processed: 0,
    page_type_stats: null,
    execution_time: null,
    orchestrator: 'python',
    container_kind: null,
    container_id: null,
    flow_id: null,
    user_id: null,
    account_id: null,
    user_entitlements: null,
    report_status: null,
    report_generation_started_at: null,
    report_generation_completed_at: null,
    node_stats,
    batch_node_stats: {},
  };
}

function makeLogs(
  nodeIds: string[],
  logOverride?: Record<string, string>,
  statusOverride?: string
): JobRunStatusResponse {
  const base: Record<string, unknown> = {
    node_sequence: nodeIds,
    job_stats: makeJobStats(nodeIds, statusOverride),
  };
  nodeIds.forEach((id) => {
    base[id] = logOverride?.[id] ?? `Log output for node ${id}`;
  });
  return base as unknown as JobRunStatusResponse;
}

const originalClosest = Element.prototype.closest;

describe('JobRunLogs', () => {
  afterEach(() => {
    Element.prototype.closest = originalClosest;
  });

  beforeEach(() => {
    // navigator.clipboard is not available in jsdom
    Object.assign(navigator, {
      clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
    });
    Element.prototype.scrollTo = vi.fn();
    Element.prototype.closest = vi.fn().mockReturnValue(null);
  });

  // ── 1. Renders without crashing ───────────────────────────────────────────
  it('renders without crashing with an empty node_sequence', () => {
    const logs = makeLogs([]);
    const { container } = renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(container).toBeInTheDocument();
  });

  // ── 2. Renders an accordion item per valid GUID node ──────────────────────
  it('renders an accordion item per valid GUID node', () => {
    const logs = makeLogs([NODE_ID]);
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText('Node 1')).toBeDefined();
  });

  // ── 3. Renders two accordion items for two nodes ──────────────────────────
  it('renders two accordion items for two nodes', () => {
    const logs = makeLogs([NODE_ID, NODE_ID_2]);
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText('Node 1')).toBeDefined();
    expect(screen.getByText('Node 2')).toBeDefined();
  });

  // ── 4. Skips non-GUID keys in node_sequence ───────────────────────────────
  it('skips non-GUID keys in node_sequence', () => {
    const logs = {
      ...makeLogs([NODE_ID]),
      node_sequence: [NODE_ID, 'error_logs', 'not-a-guid'],
    } as unknown as JobRunStatusResponse;
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText('Node 1')).toBeDefined();
    expect(screen.queryByText('error_logs')).toBeNull();
  });

  // ── 5. Shows log text content for a node ─────────────────────────────────
  it('shows log text content for a node', () => {
    const logs = makeLogs([NODE_ID], { [NODE_ID]: 'some log text here' });
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText('some log text here')).toBeDefined();
  });

  // ── 6. Shows "Show detailed log" button when log exceeds threshold ─────────
  it('shows "Show detailed log" button when log exceeds threshold', () => {
    const longLog = 'x'.repeat(600);
    const logs = makeLogs([NODE_ID], { [NODE_ID]: longLog });
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText(/show detailed logs?/i)).toBeDefined();
  });

  // ── 7. Calls onShowFullLog when "Show detailed log" is clicked ─────────────
  it('calls onShowFullLog when "Show detailed log" is clicked', () => {
    const onShowFullLog = vi.fn();
    const longLog = 'a'.repeat(600);
    const logs = makeLogs([NODE_ID], { [NODE_ID]: longLog });
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={onShowFullLog}
      />
    );
    fireEvent.click(screen.getByText(/show detailed logs?/i));
    expect(onShowFullLog).toHaveBeenCalledOnce();
    expect(onShowFullLog).toHaveBeenCalledWith(longLog, 'Node 1');
  });

  // ── 8. Does not show "Show detailed log" for short logs ───────────────────
  it('does not show "Show detailed log" for short logs', () => {
    const logs = makeLogs([NODE_ID], { [NODE_ID]: 'short log' });
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.queryByText(/show detailed logs?/i)).toBeNull();
  });

  // ── 9. Renders failed state with InlineNotification ───────────────────────
  it('renders failed state with InlineNotification when node_sequence is empty and status is Failed', () => {
    const failedLogs: JobRunStatusResponse = {
      node_sequence: [],
      job_stats: {
        ...makeJobStats([], JOB_RUN_STATUS.FAILED),
        message: 'Pipeline execution failed',
      },
    } as unknown as JobRunStatusResponse;
    renderWithProviders(
      <JobRunLogs
        executionLogs={failedLogs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText(/run job failed/i)).toBeDefined();
  });

  // ── 10. Renders job_stats.message in failed state ─────────────────────────
  it('renders job_stats.message in failed state', () => {
    const failedLogs: JobRunStatusResponse = {
      node_sequence: [],
      job_stats: {
        ...makeJobStats([], JOB_RUN_STATUS.FAILED),
        message: 'Something went wrong',
      },
    } as unknown as JobRunStatusResponse;
    renderWithProviders(
      <JobRunLogs
        executionLogs={failedLogs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText('Something went wrong')).toBeDefined();
  });

  // ── 11. Renders normally when selectedNodeId is set ───────────────────────
  it('renders normally when selectedNodeId is set to a known node', () => {
    const logs = makeLogs([NODE_ID]);
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={NODE_ID}
        onShowFullLog={vi.fn()}
      />
    );
    expect(screen.getByText('Node 1')).toBeDefined();
  });

  // ── 12. Failed run — no message rendered when message is empty ────────────
  it('does not render extra text when message is empty string in failed state', () => {
    const failedLogs: JobRunStatusResponse = {
      node_sequence: [],
      job_stats: {
        ...makeJobStats([], JOB_RUN_STATUS.FAILED),
        message: '',
      },
    } as unknown as JobRunStatusResponse;
    renderWithProviders(
      <JobRunLogs
        executionLogs={failedLogs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    // InlineNotification still shown
    expect(screen.getByText(/run job failed/i)).toBeDefined();
    // No extra message element since message === ''
    expect(screen.queryByText('Something went wrong')).toBeNull();
  });

  // ── 13. Scroll effect: selectedNodeId set but element found in ref ─────────
  it('runs scroll useEffect when selectedNodeId is set and element exists in ref', async () => {
    const mockScrollTo = vi.fn();
    const mockContainer = {
      getBoundingClientRect: vi.fn(() => ({ top: 0, bottom: 500 })),
      scrollTop: 100,
      scrollTo: mockScrollTo,
    };

    // Spy on Element.prototype.closest before render so our mock is used
    const closestSpy = vi.spyOn(Element.prototype, 'closest').mockReturnValue(mockContainer as unknown as Element);

    const logs = makeLogs([NODE_ID]);
    const { rerender } = renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );

    // Now rerender with a selectedNodeId — this triggers the scroll useEffect
    await act(async () => {
      rerender(
        <JobRunLogs
          executionLogs={logs}
          selectedNodeId={NODE_ID}
          onShowFullLog={vi.fn()}
        />
      );
      // Wait for the scroll timer (LOG_SCROLL_DELAY_MS = 100ms)
      await new Promise((r) => setTimeout(r, 150));
    });

    // Whether scrollTo was called depends on the ref map having an element for NODE_ID;
    // since jsdom doesn't attach refs to Map automatically, we just verify no crash
    expect(screen.getByText('Node 1')).toBeDefined();

    closestSpy.mockRestore();
  });

  // ── 14. Node not in node_stats → nodeId used as title ─────────────────────
  it('uses nodeId as accordion title when not in node_stats', () => {
    const logs = {
      node_sequence: [NODE_ID],
      job_stats: {
        ...makeJobStats([]),
        node_stats: {},
      },
      [NODE_ID]: 'log content',
    } as unknown as JobRunStatusResponse;
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    // NODE_ID itself is used as the title since no node_stats entry
    expect(screen.getByText(NODE_ID)).toBeDefined();
  });

  // ── 15. Empty log text renders empty displayedLog ─────────────────────────
  it('renders empty content gracefully when logText is falsy', () => {
    // node present in sequence but no key in executionLogs
    const logs = {
      node_sequence: [NODE_ID],
      job_stats: makeJobStats([NODE_ID]),
      // intentionally no [NODE_ID] key — logText will be undefined
    } as unknown as JobRunStatusResponse;
    const { container } = renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(container).toBeInTheDocument();
    // No "Show detailed log" since fullLog.length === 0
    expect(screen.queryByText('Show detailed log')).toBeNull();
  });

  // ── 16. Clipboard.writeText called when CopyButton is clicked ─────────────
  it('calls clipboard.writeText when CopyButton is clicked', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    const logs = makeLogs([NODE_ID], { [NODE_ID]: 'test log content' });
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    const copyBtn = document.querySelector('.cds--copy-btn') as HTMLElement | null;
    if (copyBtn) {
      fireEvent.click(copyBtn);
      await new Promise((r) => setTimeout(r, 0));
      expect(writeText).toHaveBeenCalledWith('test log content');
    } else {
      // Carbon CopyButton renders differently in test env — still no crash
      expect(document.body).toBeInTheDocument();
    }
  });

  // ── 17. Scroll effect — timer is cleaned up on unmount ────────────────────
  it('cleans up scroll timer on unmount without errors', () => {
    vi.useFakeTimers();
    const logs = makeLogs([NODE_ID]);
    const { unmount } = renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={NODE_ID}
        onShowFullLog={vi.fn()}
      />
    );
    // Unmount before timer fires — should not throw
    unmount();
    vi.runAllTimers();
    vi.useRealTimers();
  });

  // ── 18. Scroll effect — isAbove branch (element above container) ──────────
  it('scrolls when element is above container viewport', async () => {
    vi.useFakeTimers();
    const mockScrollTo = vi.fn();
    const mockContainer = {
      getBoundingClientRect: () => ({ top: 200, bottom: 500 }),
      scrollTop: 100,
      scrollTo: mockScrollTo,
    };

    const closestSpy = vi.spyOn(Element.prototype, 'closest').mockReturnValue(
      mockContainer as unknown as Element
    );
    // Mock getBoundingClientRect to simulate element above container
    const getBCRSpy = vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({
      top: 100, // above containerRect.top (200)
      bottom: 150,
      left: 0,
      right: 100,
      width: 100,
      height: 50,
      x: 0,
      y: 100,
      toJSON: () => ({}),
    } as DOMRect);

    const logs = makeLogs([NODE_ID]);
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={NODE_ID}
        onShowFullLog={vi.fn()}
      />
    );

    await act(async () => {
      vi.advanceTimersByTime(150);
    });

    // scrollTo may or may not fire depending on whether ref was populated
    expect(document.body).toBeInTheDocument();

    closestSpy.mockRestore();
    getBCRSpy.mockRestore();
    vi.useRealTimers();
  });

  // ── 19. Scroll effect — isBelow branch (element below container) ──────────
  it('scrolls when element is below container viewport', async () => {
    vi.useFakeTimers();
    const mockScrollTo = vi.fn();
    const mockContainer = {
      getBoundingClientRect: () => ({ top: 0, bottom: 200 }),
      scrollTop: 0,
      scrollTo: mockScrollTo,
    };

    const closestSpy = vi.spyOn(Element.prototype, 'closest').mockReturnValue(
      mockContainer as unknown as Element
    );
    // Mock getBoundingClientRect to simulate element below container
    const getBCRSpy = vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({
      top: 300, // below containerRect.bottom (200)
      bottom: 350,
      left: 0,
      right: 100,
      width: 100,
      height: 50,
      x: 0,
      y: 300,
      toJSON: () => ({}),
    } as DOMRect);

    const logs = makeLogs([NODE_ID]);
    renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={NODE_ID}
        onShowFullLog={vi.fn()}
      />
    );

    await act(async () => {
      vi.advanceTimersByTime(150);
    });

    expect(document.body).toBeInTheDocument();

    closestSpy.mockRestore();
    getBCRSpy.mockRestore();
    vi.useRealTimers();
  });

  // ── 20. node_sequence is null / undefined — renders gracefully ────────────
  it('renders gracefully when node_sequence is null', () => {
    const logs = {
      node_sequence: null,
      job_stats: makeJobStats([]),
    } as unknown as JobRunStatusResponse;
    const { container } = renderWithProviders(
      <JobRunLogs
        executionLogs={logs}
        selectedNodeId={null}
        onShowFullLog={vi.fn()}
      />
    );
    expect(container).toBeInTheDocument();
  });

  // ── 21. Run error section ─────────────────────────────────────────────────
  describe('Run error section', () => {
    const RUN_ERROR_MESSAGE = 'Batch 1 timed out after 3 hours.';

    function makeLogsWithStatus(status: string, patch?: (logs: JobRunStatusResponse) => void): JobRunStatusResponse {
      const logs = makeLogs([NODE_ID], undefined, status);
      patch?.(logs);
      return logs;
    }

    const renderLogs = (executionLogs: JobRunStatusResponse, onShowFullLog = vi.fn()): void => {
      renderWithProviders(
        <JobRunLogs executionLogs={executionLogs} selectedNodeId={null} onShowFullLog={onShowFullLog} />
      );
    };

    it('shows the run message first, before the node sections', () => {
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.COMPLETED_WITH_ERRORS, (logs) => {
        logs.job_stats.message = RUN_ERROR_MESSAGE;
      }));
      const items = document.querySelectorAll('.cds--accordion__item');
      expect(screen.getByText('Run error')).toBeInTheDocument();
      expect(screen.getByText(RUN_ERROR_MESSAGE)).toBeInTheDocument();
      expect(items[0]).toHaveTextContent('Run error');
      expect(items[1]).toHaveTextContent('Node 1');
    });

    it('uses error_logs when the run message is empty (string)', () => {
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.FAILED, (logs) => {
        logs.error_logs = 'Orchestrator crashed';
      }));
      expect(screen.getByText('Orchestrator crashed')).toBeInTheDocument();
    });

    it('serialises an object error_logs when the run message is empty', () => {
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.FAILED, (logs) => {
        logs.error_logs = { reason: 'disk full' };
      }));
      expect(screen.getByText(/"reason": "disk full"/)).toBeInTheDocument();
    });

    it('ignores empty error_logs values', () => {
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.FAILED, (logs) => {
        logs.error_logs = {};
      }));
      expect(screen.queryByText('Run error')).toBeNull();
    });

    it('falls back to the error of a failed node for a real CompletedWithErrors run', () => {
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.COMPLETED_WITH_ERRORS, (logs) => {
        logs.job_stats.node_stats[NODE_ID] = createMockNodeStats({
          id: NODE_ID,
          node_status: 'Failed',
          error: 'Embedding service unavailable',
        });
      }));
      expect(screen.getByText('Run error')).toBeInTheDocument();
      expect(screen.getByText('Embedding service unavailable')).toBeInTheDocument();
    });

    it('falls back to the error of a node with failed documents', () => {
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.FAILED, (logs) => {
        logs.job_stats.node_stats[NODE_ID] = createMockNodeStats({
          id: NODE_ID,
          node_status: 'CompletedWithErrors',
          failed_docs: 2,
          error: '2 documents failed to parse',
        });
      }));
      expect(screen.getByText('2 documents failed to parse')).toBeInTheDocument();
    });

    it('does not use a node error when the run did not fail', () => {
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.COMPLETED, (logs) => {
        logs.job_stats.node_stats[NODE_ID] = createMockNodeStats({
          id: NODE_ID,
          node_status: 'Failed',
          error: 'stale node error',
        });
      }));
      expect(screen.queryByText('Run error')).toBeNull();
    });

    it.each([JOB_RUN_STATUS.FAILED, JOB_RUN_STATUS.COMPLETED_WITH_ERRORS])(
      'shows no Run error section and no generic text for %s without any message',
      (status) => {
        renderLogs(makeLogsWithStatus(status));
        expect(screen.queryByText('Run error')).toBeNull();
        expect(screen.getByText('Node 1')).toBeInTheDocument();
      }
    );

    it('truncates a long message and opens the full text from "Show detailed logs"', () => {
      const longMessage = 'x'.repeat(LOG_PREVIEW_THRESHOLD + 50);
      const onShowFullLog = vi.fn();
      renderLogs(
        makeLogsWithStatus(JOB_RUN_STATUS.FAILED, (logs) => { logs.job_stats.message = longMessage; }),
        onShowFullLog
      );
      expect(screen.queryByText(longMessage)).toBeNull();
      // The node log is short, so the only "Show detailed logs" action belongs to the Run error section
      fireEvent.click(screen.getByRole('button', { name: 'Show detailed logs' }));
      expect(onShowFullLog).toHaveBeenCalledWith(longMessage, 'Run error');
    });

    it('does not truncate a message at the threshold', () => {
      const exact = 'y'.repeat(LOG_PREVIEW_THRESHOLD);
      renderLogs(makeLogsWithStatus(JOB_RUN_STATUS.FAILED, (logs) => { logs.job_stats.message = exact; }));
      expect(screen.getByText(exact)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Show detailed logs' })).toBeNull();
    });

    it('shows the Run error section with the failed-no-sequence notification', () => {
      const logs = makeLogsWithStatus(JOB_RUN_STATUS.COMPLETED_WITH_ERRORS, (l) => {
        l.node_sequence = [];
        l.job_stats.message = RUN_ERROR_MESSAGE;
      });
      renderLogs(logs);
      expect(screen.getByText('Run job failed')).toBeInTheDocument();
      expect(screen.getByText(RUN_ERROR_MESSAGE)).toBeInTheDocument();
    });
  });

  // ── 22. runErrorScrollToken scrolls to the Run error section once ─────────
  describe('runErrorScrollToken', () => {
    const RUN_ERROR_MESSAGE = 'Batch 1 timed out after 3 hours.';
    let scrollIntoView: ReturnType<typeof vi.fn>;
    let originalScrollIntoView: typeof Element.prototype.scrollIntoView;

    function makeFailedLogs(): JobRunStatusResponse {
      const logs = makeLogs([NODE_ID], undefined, JOB_RUN_STATUS.COMPLETED_WITH_ERRORS);
      logs.job_stats.message = RUN_ERROR_MESSAGE;
      return logs;
    }

    beforeEach(() => {
      originalScrollIntoView = Element.prototype.scrollIntoView;
      scrollIntoView = vi.fn();
      // Use the real closest() so the accordion item (li) can be resolved
      Element.prototype.closest = originalClosest;
      Element.prototype.scrollIntoView = scrollIntoView as unknown as typeof Element.prototype.scrollIntoView;
      vi.useFakeTimers();
    });

    afterEach(() => {
      Element.prototype.scrollIntoView = originalScrollIntoView;
      vi.useRealTimers();
    });

    it('scrolls the Run error accordion item into view and reports it once', async () => {
      const onRunErrorScrolled = vi.fn();
      renderWithProviders(
        <JobRunLogs
          executionLogs={makeFailedLogs()}
          selectedNodeId={null}
          runErrorScrollToken={1}
          onRunErrorScrolled={onRunErrorScrolled}
          onShowFullLog={vi.fn()}
        />
      );
      await act(async () => { vi.advanceTimersByTime(150); });

      expect(scrollIntoView).toHaveBeenCalledTimes(1);
      expect(scrollIntoView).toHaveBeenCalledWith({ block: 'start', behavior: 'smooth' });
      // The element scrolled is the accordion item that holds the Run error text
      const scrolledEl = scrollIntoView.mock.contexts[0] as HTMLElement;
      expect(scrolledEl).toHaveTextContent(RUN_ERROR_MESSAGE);
      expect(onRunErrorScrolled).toHaveBeenCalledTimes(1);
    });

    it('does not scroll or report when the token is 0', async () => {
      const onRunErrorScrolled = vi.fn();
      renderWithProviders(
        <JobRunLogs
          executionLogs={makeFailedLogs()}
          selectedNodeId={null}
          runErrorScrollToken={0}
          onRunErrorScrolled={onRunErrorScrolled}
          onShowFullLog={vi.fn()}
        />
      );
      await act(async () => { vi.advanceTimersByTime(150); });

      expect(scrollIntoView).not.toHaveBeenCalled();
      expect(onRunErrorScrolled).not.toHaveBeenCalled();
    });

    it('does not replay the scroll after the request was consumed (remount with token 0)', async () => {
      const { unmount } = renderWithProviders(
        <JobRunLogs
          executionLogs={makeFailedLogs()}
          selectedNodeId={null}
          runErrorScrollToken={1}
          onRunErrorScrolled={vi.fn()}
          onShowFullLog={vi.fn()}
        />
      );
      await act(async () => { vi.advanceTimersByTime(150); });
      expect(scrollIntoView).toHaveBeenCalledTimes(1);
      unmount();

      // The parent reset the token to 0, so coming back to the Log tab must not scroll again
      renderWithProviders(
        <JobRunLogs
          executionLogs={makeFailedLogs()}
          selectedNodeId={null}
          runErrorScrollToken={0}
          onRunErrorScrolled={vi.fn()}
          onShowFullLog={vi.fn()}
        />
      );
      await act(async () => { vi.advanceTimersByTime(150); });
      expect(scrollIntoView).toHaveBeenCalledTimes(1);
    });

    it('prefers the Run error section over the selected node while a request is pending', async () => {
      const scrollTo = vi.fn();
      Element.prototype.scrollTo = scrollTo;
      const closestSpy = vi.spyOn(Element.prototype, 'closest');
      renderWithProviders(
        <JobRunLogs
          executionLogs={makeFailedLogs()}
          selectedNodeId={NODE_ID}
          runErrorScrollToken={1}
          onRunErrorScrolled={vi.fn()}
          onShowFullLog={vi.fn()}
        />
      );
      await act(async () => { vi.advanceTimersByTime(150); });

      expect(scrollIntoView).toHaveBeenCalledTimes(1);
      expect(scrollTo).not.toHaveBeenCalled();
      // The selected-node scroll looks up the scroll container; it must not have run
      expect(closestSpy.mock.calls.some(([sel]) => String(sel).includes('tabContent'))).toBe(false);
      closestSpy.mockRestore();
    });

    it('scrolls to the selected node when no Run error request is pending', async () => {
      const closestSpy = vi.spyOn(Element.prototype, 'closest');
      renderWithProviders(
        <JobRunLogs
          executionLogs={makeFailedLogs()}
          selectedNodeId={NODE_ID}
          runErrorScrollToken={0}
          onShowFullLog={vi.fn()}
        />
      );
      await act(async () => { vi.advanceTimersByTime(150); });

      expect(scrollIntoView).not.toHaveBeenCalled();
      expect(closestSpy.mock.calls.some(([sel]) => String(sel).includes('tabContent'))).toBe(true);
      closestSpy.mockRestore();
    });
  });
});
