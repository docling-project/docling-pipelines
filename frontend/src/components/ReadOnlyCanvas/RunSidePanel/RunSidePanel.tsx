/**
 * @fileoverview Right side panel for the pipeline run viewer showing job run logs and node details.
 * Contains two tabs: Log Details (accordion of node logs) and Node Summary (node metadata).
 *
 * Behaviour:
 *  - Log Details tab is disabled when there is no node_sequence
 *  - Node Summary tab is hidden for failed runs with an empty node_sequence
 *  - "Show detailed log" modal includes a CopyButton for one-click clipboard copy
 */

import { useState, useCallback, type JSX } from 'react';
import { CopyButton } from '@carbon/react';
import { Close } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import type { JobRunStatusResponse } from '@/types';
import { isRunFailureStatus } from '@/constants/jobRunStatus';
import {
  LOG_DOWNLOAD_MIME_TYPE,
  LOG_DOWNLOAD_FILENAME_PREFIX,
  LOG_SECTION_SEPARATOR,
} from '@/constants/runSidePanel';
import { JobRunLogs } from './JobRunLogs';
import { NodeSummary } from './NodeSummary';
import { messages } from './RunSidePanel.messages';
import styles from './RunSidePanel.module.scss';

interface RunSidePanelProps {
  executionLogs: JobRunStatusResponse;
  selectedNodeId: string | null;
  /** Changes each time the user asks to jump to the Run error section; 0 = no request. */
  runErrorScrollToken?: number;
  /** Called once JobRunLogs has scrolled to the Run error section, so the request is consumed once. */
  onRunErrorScrolled?: () => void;
  activeTabIndex: number;
  onTabChange: (idx: number) => void;
  onClose: () => void;
}

export function RunSidePanel({
  executionLogs,
  selectedNodeId,
  runErrorScrollToken = 0,
  onRunErrorScrolled,
  activeTabIndex,
  onTabChange,
  onClose,
}: RunSidePanelProps): JSX.Element {
  const intl = useIntl();
  const [showFullLog, setShowFullLog] = useState<string | null>(null);
  const [showFullLogTitle, setShowFullLogTitle] = useState<string | null>(null);

  const { node_sequence, job_stats } = executionLogs;

  // Log Details tab is disabled when there are no per-node logs
  const hasNodeSequence = node_sequence && node_sequence.length > 0;
  const isFailedNoSequence = !hasNodeSequence && isRunFailureStatus(job_stats?.status);

  // Node Summary tab hidden for failed runs that have no per-node sequence
  const showNodeSummaryTab = !isFailedNoSequence;

  // Without the Node summary tab, the Log tab is the only one that can be shown
  const effectiveTabIndex = showNodeSummaryTab ? activeTabIndex : 1;

  const selectedNodeMetadata = selectedNodeId
    ? executionLogs.node_metadata.find((m) => m.id === selectedNodeId)
    : null;

  const handleDownloadLogs = useCallback(() => {
    const logsContent = (node_sequence ?? [])
      .map((nodeId) => {
        const logText = (executionLogs as Record<string, unknown>)[nodeId];
        const nodeStat = job_stats.node_stats[nodeId];
        const name = nodeStat ? nodeStat.name : nodeId;
        return `${LOG_SECTION_SEPARATOR(name)}${logText ? String(logText) : '[No logs]'}`;
      })
      .join('\n');

    const blob = new Blob([logsContent], { type: LOG_DOWNLOAD_MIME_TYPE });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${LOG_DOWNLOAD_FILENAME_PREFIX}${job_stats.job_run_id}.txt`;
    link.click();
    URL.revokeObjectURL(url);
  }, [node_sequence, job_stats, executionLogs]);

  const handleShowFullLog = useCallback((log: string, title: string) => {
    setShowFullLog(log);
    setShowFullLogTitle(title);
  }, []);

  const handleCloseModal = useCallback(() => {
    setShowFullLog(null);
    setShowFullLogTitle(null);
  }, []);

  return (
    <div className={styles.tabsContainer}>
      {/* Header: title + close button + tab list */}
      <div className={styles.panelHeaderContainer}>
        <div className={styles.panelTitleRow}>
          <h3 className={styles.panelTitle}>{intl.formatMessage(messages.panelTitle)}</h3>
          <button
            className={styles.closeButton}
            onClick={onClose}
            title={intl.formatMessage(messages.close)}
            aria-label={intl.formatMessage(messages.close)}
          >
            <Close size={20} />
          </button>
        </div>
        <div className={styles.tabList} role="tablist">
          {showNodeSummaryTab && (
            <button
              role="tab"
              aria-selected={effectiveTabIndex === 0}
              className={`${styles.tabButton} ${effectiveTabIndex === 0 ? styles.activeTab : ''}`}
              onClick={() => { onTabChange(0); }}
            >
              {intl.formatMessage(messages.tabNodeSummary)}
            </button>
          )}
          <button
            role="tab"
            aria-selected={effectiveTabIndex === 1}
            className={`${styles.tabButton} ${effectiveTabIndex === 1 ? styles.activeTab : ''}`}
            onClick={() => { onTabChange(1); }}
            disabled={!hasNodeSequence && !isFailedNoSequence}
          >
            {intl.formatMessage(messages.tabLogDetails)}
          </button>
        </div>
      </div>

      {/* Tab content */}
      <div className={styles.tabContent}>
        {effectiveTabIndex === 0 && (
          selectedNodeMetadata ? (
            <NodeSummary
              nodeMetadata={selectedNodeMetadata}
              jobStats={executionLogs.job_stats}
            />
          ) : (
            <div className={styles.emptyTabContent}>
              <p>{intl.formatMessage(messages.nodeSummaryEmpty)}</p>
            </div>
          )
        )}

        {effectiveTabIndex === 1 && (
          <JobRunLogs
            executionLogs={executionLogs}
            selectedNodeId={selectedNodeId}
            runErrorScrollToken={runErrorScrollToken}
            onRunErrorScrolled={onRunErrorScrolled}
            onShowFullLog={handleShowFullLog}
            onDownloadLogs={handleDownloadLogs}
          />
        )}
      </div>

      {/* "Show detailed log" modal with CopyButton for one-click clipboard copy */}
      {showFullLog && (
        <div className={styles.fullLogModal}>
          <div className={styles.fullLogContent}>
            <div className={styles.fullLogHeader}>
              <h4>{showFullLogTitle}</h4>
              <div className={styles.fullLogHeaderActions}>
                <CopyButton
                  onClick={() => {
                    void navigator.clipboard.writeText(showFullLog ?? '').catch(() => {});
                  }}
                  iconDescription={intl.formatMessage(messages.copyToClipboard)}
                  feedback={intl.formatMessage(messages.copied)}
                  feedbackTimeout={2000}
                />
                <button
                  className={styles.closeButton}
                  onClick={handleCloseModal}
                  title={intl.formatMessage(messages.close)}
                >
                  <Close size={20} />
                </button>
              </div>
            </div>
            <pre className={styles.fullLogText}>{showFullLog}</pre>
          </div>
        </div>
      )}
    </div>
  );
}
