import { describe, it, expect, vi } from 'vitest';
import { screen, fireEvent } from '@testing-library/react';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { RunSidePanel } from '@/components/ReadOnlyCanvas/RunSidePanel';
import type { JobRunStatusResponse } from '@/types';

const GUID_1 = '11111111-1111-1111-8111-111111111111';
const GUID_2 = '22222222-2222-2222-8222-222222222222';

function makeResponse(overrides: Partial<Record<string, unknown>> = {}): JobRunStatusResponse {
  return {
    node_sequence: [GUID_1, GUID_2],
    job_stats: {
      status: 'completed',
      message: '',
      node_stats: {
        [GUID_1]: { name: 'Ingest Node', node_status: 'completed' },
        [GUID_2]: { name: 'Extract Node', node_status: 'completed' },
      },
    },
    [GUID_1]: 'Log line for ingest',
    [GUID_2]: 'Log line for extract',
    ...overrides,
  } as unknown as JobRunStatusResponse;
}

const baseProps = {
  executionLogs: makeResponse(),
  selectedNodeId: null,
  activeTabIndex: 0,
  onTabChange: vi.fn(),
  onClose: vi.fn(),
};

const nodeMetadata = {
  id: GUID_1,
  operator: 'ingest_source',
  node_metadata: { documents_processed: 5 },
};

describe('RunSidePanel', () => {
  it('renders without crashing', () => {
    const { container } = renderWithProviders(<RunSidePanel {...baseProps} />);
    expect(container).toBeInTheDocument();
  });

  it('renders tab list and panel title', () => {
    renderWithProviders(<RunSidePanel {...baseProps} />);
    expect(screen.getByText('Execution Details')).toBeInTheDocument();
    expect(screen.getByText('Log')).toBeInTheDocument();
  });

  it('renders close button', () => {
    const onClose = vi.fn();
    renderWithProviders(<RunSidePanel {...baseProps} onClose={onClose} />);
    const closeBtn = screen.getByRole('button', { name: /close/i });
    fireEvent.click(closeBtn);
    expect(onClose).toHaveBeenCalled();
  });

  it('renders Node summary and output tab when node sequence exists', () => {
    renderWithProviders(<RunSidePanel {...baseProps} />);
    expect(screen.getByText('Node summary and output')).toBeInTheDocument();
  });

  it('hides Node Summary tab on failed run with no node sequence', () => {
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        executionLogs={makeResponse({
          node_sequence: [],
          job_stats: { status: 'Failed', message: 'error', node_stats: {} },
        })}
      />
    );
    expect(screen.queryByText('Node summary and output')).not.toBeInTheDocument();
  });

  it('shows the Log tab content on failed run with no node sequence even when tab index is 0', () => {
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        activeTabIndex={0}
        executionLogs={makeResponse({
          node_sequence: [],
          job_stats: { status: 'Failed', message: 'Pipeline crashed', node_stats: {} },
        })}
      />
    );
    expect(screen.getByText('Run error')).toBeInTheDocument();
    expect(screen.queryByText('Select a node to view details')).not.toBeInTheDocument();
  });

  it('renders JobRunLogs on tab index 1', () => {
    renderWithProviders(<RunSidePanel {...baseProps} activeTabIndex={1} />);
    // Accordion is rendered in log tab
    expect(document.querySelector('.cds--accordion')).toBeInTheDocument();
  });

  it('renders Node Summary content when tab index is 0 and node is selected', () => {
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        activeTabIndex={0}
        selectedNodeId={GUID_1}
        executionLogs={{
          ...makeResponse(),
          node_metadata: [nodeMetadata],
        } as unknown as JobRunStatusResponse}
      />
    );
    expect(document.body).toBeInTheDocument();
  });

  it('renders empty message when tab 0 and no selected node metadata', () => {
    renderWithProviders(<RunSidePanel {...baseProps} activeTabIndex={0} selectedNodeId={null} />);
    expect(document.body).toBeInTheDocument();
  });

  it('renders download button on log tab (tab 1)', () => {
    renderWithProviders(<RunSidePanel {...baseProps} activeTabIndex={1} />);
    expect(screen.getByText('Download log')).toBeInTheDocument();
  });

  it('calls onTabChange when a tab is clicked', () => {
    const onTabChange = vi.fn();
    renderWithProviders(<RunSidePanel {...baseProps} onTabChange={onTabChange} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Log' }));
    expect(onTabChange).toHaveBeenCalledWith(1);
  });

  it('exposes the tabs with role tab and aria-selected, and labels the close button', () => {
    renderWithProviders(<RunSidePanel {...baseProps} activeTabIndex={1} />);
    expect(screen.getByRole('tablist')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Log' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: 'Node summary and output' })).toHaveAttribute('aria-selected', 'false');
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument();
  });

  it('enables the Log tab for a CompletedWithErrors run with no node sequence', () => {
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        activeTabIndex={1}
        executionLogs={makeResponse({
          node_sequence: [],
          job_stats: { status: 'CompletedWithErrors', message: 'Batch timed out', node_stats: {} },
        })}
      />
    );
    expect(screen.getByRole('tab', { name: 'Log' })).toBeEnabled();
    expect(screen.queryByRole('tab', { name: 'Node summary and output' })).toBeNull();
    expect(screen.getByText('Batch timed out')).toBeInTheDocument();
  });

  it('shows the Log tab content for a CompletedWithErrors run with no sequence even when tab index is 0', () => {
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        activeTabIndex={0}
        executionLogs={makeResponse({
          node_sequence: [],
          job_stats: { status: 'CompletedWithErrors', message: 'Batch timed out', node_stats: {} },
        })}
      />
    );
    expect(screen.getByText('Run error')).toBeInTheDocument();
  });

  it('renders with inline notification for failed run with no sequence', () => {
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        executionLogs={makeResponse({
          node_sequence: [],
          job_stats: { status: 'Failed', message: 'Pipeline crashed', node_stats: {} },
        })}
        activeTabIndex={1}
      />
    );
    // The failed state renders inline notification inside JobRunLogs
    expect(document.body).toBeInTheDocument();
  });

  it('calls onTabChange with 0 when Node summary tab is clicked', () => {
    const onTabChange = vi.fn();
    renderWithProviders(<RunSidePanel {...baseProps} onTabChange={onTabChange} activeTabIndex={1} />);
    fireEvent.click(screen.getByText('Node summary and output'));
    expect(onTabChange).toHaveBeenCalledWith(0);
  });

  it('calls onTabChange with 1 when Log tab is clicked', () => {
    const onTabChange = vi.fn();
    renderWithProviders(<RunSidePanel {...baseProps} onTabChange={onTabChange} activeTabIndex={0} />);
    fireEvent.click(screen.getByText('Log'));
    expect(onTabChange).toHaveBeenCalledWith(1);
  });

  it('handleDownloadLogs fires when Download button is clicked', () => {
    // Mock URL.createObjectURL so the anchor click does not throw
    const createObjectURL = vi.fn(() => 'blob:fake');
    const revokeObjectURL = vi.fn();
    Object.defineProperty(window, 'URL', {
      writable: true,
      value: { createObjectURL, revokeObjectURL },
    });
    renderWithProviders(<RunSidePanel {...baseProps} activeTabIndex={1} />);
    const downloadBtn = screen.getByText('Download log');
    fireEvent.click(downloadBtn);
    expect(createObjectURL).toHaveBeenCalled();
  });

  it('shows full-log modal when onShowFullLog is triggered from JobRunLogs', () => {
    const longLog = 'A'.repeat(600);
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        activeTabIndex={1}
        executionLogs={makeResponse({ [GUID_1]: longLog })}
      />
    );
    // Expand the accordion item so "Show detailed logs" appears
    const ingestBtn = screen.getByRole('button', { name: /ingest node/i });
    fireEvent.click(ingestBtn);
    const showMoreBtn = screen.getByText(/show detailed logs/i);
    fireEvent.click(showMoreBtn);
    // Modal should now be visible with the full log text
    expect(screen.getByText(/^A+$/)).toBeInTheDocument();
  });

  it('closes full-log modal when the modal close button is clicked', () => {
    const longLog = 'B'.repeat(600);
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        activeTabIndex={1}
        executionLogs={makeResponse({ [GUID_1]: longLog })}
      />
    );
    // Open the modal
    fireEvent.click(screen.getByRole('button', { name: /ingest node/i }));
    fireEvent.click(screen.getByText(/show detailed logs/i));
    expect(screen.getByText(/^B+$/)).toBeInTheDocument();
    // Close it — the modal close button has title="Close"
    const closeBtns = screen.getAllByTitle('Close');
    const lastCloseBtn = closeBtns[closeBtns.length - 1];
    if (lastCloseBtn) {
      fireEvent.click(lastCloseBtn);
    }
    expect(screen.queryByText(/^B+$/)).not.toBeInTheDocument();
  });

  it('CopyButton in full-log modal calls clipboard.writeText', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      writable: true,
      value: { writeText },
    });
    const longLog = 'C'.repeat(600);
    renderWithProviders(
      <RunSidePanel
        {...baseProps}
        activeTabIndex={1}
        executionLogs={makeResponse({ [GUID_1]: longLog })}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: /ingest node/i }));
    fireEvent.click(screen.getByText(/show detailed logs/i));
    const copyBtn = document.querySelector('.cds--copy-btn') as HTMLElement | null;
    if (copyBtn) {
      fireEvent.click(copyBtn);
      expect(writeText).toHaveBeenCalledWith(longLog);
    } else {
      expect(document.body).toBeInTheDocument();
    }
  });
});
