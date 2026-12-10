/**
 * @fileoverview Job run logs accordion component.
 * Displays one accordion item per node with log text, copy button, and "Show detailed log" link.
 *
 * Behaviour:
 *  - All accordion items open by default
 *  - Non-GUID nodeIds are skipped (e.g. error_logs key)
 *  - CopyButton per accordion item
 *  - Scroll to selected node via per-item ref map
 *  - Failed run with no node_sequence shows InlineNotification + job_stats.message
 */

import type React from 'react';
import { useMemo, useEffect, useRef, useCallback } from 'react';
import { Accordion, AccordionItem, Button, CopyButton, InlineNotification } from '@carbon/react';
import { Document, Download } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { RunErrorIcon } from './RunErrorIcon';
import type { JobRunStatusResponse } from '@/types';
import { JOB_RUN_STATUS } from '@/constants/jobRunStatus';
import { LOG_SCROLL_DELAY_MS, LOG_PREVIEW_THRESHOLD } from '@/constants/runSidePanel';
import { messages } from './JobRunLogs.messages';
import styles from './JobRunLogs.module.scss';

interface JobRunLogsProps {
  executionLogs: JobRunStatusResponse;
  selectedNodeId: string | null;
  /** Changes each time the user asks to jump to the Run error section; 0 = no request. */
  runErrorScrollToken?: number;
  onShowFullLog: (log: string, title: string) => void;
  onDownloadLogs?: () => void;
}

const GUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const isValidGuid = (str: string): boolean => GUID_REGEX.test(str);

export function JobRunLogs({
  executionLogs,
  selectedNodeId,
  runErrorScrollToken = 0,
  onShowFullLog,
  onDownloadLogs,
}: JobRunLogsProps): React.JSX.Element {
  const intl = useIntl();
  const { node_sequence, job_stats } = executionLogs;
  const isFailedNoSequence =
    (!node_sequence || node_sequence.length === 0) &&
    job_stats?.status?.toLowerCase() === JOB_RUN_STATUS.FAILED.toLowerCase();

  const runErrorMessage = useMemo(() => {
    if (job_stats?.message && typeof job_stats.message === 'string' && job_stats.message.trim().length > 0) {
      return job_stats.message;
    }
    const rawErrorLogs = (executionLogs as Record<string, unknown>).error_logs;
    if (rawErrorLogs) {
      if (typeof rawErrorLogs === 'string' && rawErrorLogs.trim().length > 0) {
        return rawErrorLogs;
      }
      if (typeof rawErrorLogs === 'object') {
        const str = JSON.stringify(rawErrorLogs, null, 2);
        if (str !== '{}' && str !== '[]') {
          return str;
        }
      }
    }
    const isFailedStatus =
      job_stats?.status?.toLowerCase() === JOB_RUN_STATUS.FAILED.toLowerCase() ||
      job_stats?.status?.toLowerCase() === 'completed_with_errors' ||
      (job_stats?.failed_docs ?? 0) > 0;

    if (isFailedStatus && job_stats?.node_stats) {
      for (const nodeStat of Object.values(job_stats.node_stats)) {
        const nodeStatus = nodeStat.node_status?.toLowerCase() ?? '';
        const failedDocCount = typeof nodeStat.failed_docs === 'number' ? nodeStat.failed_docs : 0;
        if (nodeStatus === 'failed' || failedDocCount > 0) {
          const nodeError = nodeStat.error;
          if (typeof nodeError === 'string' && nodeError.trim().length > 0) {
            return nodeError;
          }
        }
      }
    }

    return null;
  }, [job_stats, executionLogs]);

  const nodeNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    node_sequence?.forEach((nodeId) => {
      const nodeStat = job_stats?.node_stats?.[nodeId];
      map[nodeId] = nodeStat ? nodeStat.name : nodeId;
    });
    return map;
  }, [node_sequence, job_stats?.node_stats]);

  // Per-item ref map for reliable scroll-to-selected behaviour
  const itemRefs = useRef<Map<string, HTMLDivElement | null>>(new Map());
  const setItemRef = useCallback((nodeId: string, el: HTMLDivElement | null) => {
    if (el) { itemRefs.current.set(nodeId, el); }
    else { itemRefs.current.delete(nodeId); }
  }, []);

  // Ref to the Run error accordion content, used to scroll it into view
  const runErrorRef = useRef<HTMLDivElement | null>(null);

  // Scroll to the Run error accordion when the user clicks "View" on the failure banner
  useEffect(() => {
    if (runErrorScrollToken === 0) { return; }
    const timer = setTimeout(() => {
      const el = runErrorRef.current;
      if (!el) { return; }
      const scrollContainer = el.closest('[class*="tabContent"]');
      if (!scrollContainer) { return; }
      // Align the accordion header (not just its body) with the top of the panel
      const item = el.closest('li') ?? el;
      const itemRect = item.getBoundingClientRect();
      const containerRect = scrollContainer.getBoundingClientRect();
      const targetScroll = scrollContainer.scrollTop + (itemRect.top - containerRect.top) - 20;
      scrollContainer.scrollTo({ top: Math.max(targetScroll, 0), behavior: 'smooth' });
    }, LOG_SCROLL_DELAY_MS);
    return () => { clearTimeout(timer); };
  }, [runErrorScrollToken]);

  // Auto-scroll to the selected node's accordion item
  useEffect(() => {
    // A pending "View" request (Run error) takes priority over the selected node
    if (!selectedNodeId || runErrorScrollToken > 0) { return; }
    const timer = setTimeout(() => {
      const el = itemRefs.current.get(selectedNodeId);
      if (!el) { return; }
      // Scroll within the nearest [class*="tabContent"] ancestor
      const scrollContainer = el.closest('[class*="tabContent"]');
      if (scrollContainer) {
        const elRect = el.getBoundingClientRect();
        const containerRect = scrollContainer.getBoundingClientRect();
        const isAbove = elRect.top < containerRect.top;
        const isBelow = elRect.bottom > containerRect.bottom;
        if (isAbove || isBelow) {
          const targetScroll =
            scrollContainer.scrollTop + (elRect.top - containerRect.top) - 20;
          scrollContainer.scrollTo({ top: targetScroll, behavior: 'smooth' });
        }
      }
    }, LOG_SCROLL_DELAY_MS);
    return () => { clearTimeout(timer); };
  }, [selectedNodeId, executionLogs, runErrorScrollToken]);

  const isRunErrorTruncated = runErrorMessage ? runErrorMessage.length > LOG_PREVIEW_THRESHOLD : false;
  const displayedRunError = (runErrorMessage && isRunErrorTruncated)
    ? `${runErrorMessage.slice(0, LOG_PREVIEW_THRESHOLD)}...`
    : (runErrorMessage ?? '');

  // Failed run with no per-node logs — show error notification + job_stats.message
  if (isFailedNoSequence) {
    return (
      <div className={styles.logsContainer}>
        {onDownloadLogs && (
          <div className={styles.downloadLogButtonWrapper}>
            <Button
              kind="tertiary"
              size="sm"
              renderIcon={Download}
              onClick={onDownloadLogs}
            >
              {intl.formatMessage(messages.downloadLog)}
            </Button>
          </div>
        )}
        <InlineNotification
          kind="error"
          title={intl.formatMessage(messages.errorTitle)}
          subtitle={intl.formatMessage(messages.errorSubtitle)}
          lowContrast
          hideCloseButton
          className={styles.inlineNotification}
        />
        {runErrorMessage && (
          <Accordion>
            <AccordionItem
              title={
                <div className={styles.accordionTitleRow}>
                  <RunErrorIcon size={20} className={styles.runErrorIcon} />
                  <span>{intl.formatMessage(messages.runError)}</span>
                </div>
              }
              open
            >
              <div className={styles.logContent}>
                <div className={styles.logRow}>
                  <div className={styles.displayedLogContent}>{displayedRunError}</div>
                  <CopyButton
                    onClick={() => { void navigator.clipboard.writeText(runErrorMessage).catch(() => {}); }}
                    iconDescription={intl.formatMessage(messages.copyToClipboard)}
                    feedback={intl.formatMessage(messages.copied)}
                    feedbackTimeout={2000}
                    autoAlign
                  />
                </div>
                {isRunErrorTruncated && (
                  <div className={styles.showMoreLink}>
                    <button
                      type="button"
                      className={styles.showMoreButton}
                      onClick={() => {
                        onShowFullLog(runErrorMessage, intl.formatMessage(messages.runError));
                      }}
                    >
                      {intl.formatMessage(messages.showDetailedLogs)}
                    </button>
                  </div>
                )}
              </div>
            </AccordionItem>
          </Accordion>
        )}
      </div>
    );
  }

  return (
    <div className={styles.logsContainer}>
      {onDownloadLogs && (
        <div className={styles.downloadLogButtonWrapper}>
          <Button
            kind="tertiary"
            size="sm"
            renderIcon={Download}
            onClick={onDownloadLogs}
          >
            {intl.formatMessage(messages.downloadLog)}
          </Button>
        </div>
      )}

      <Accordion>
        {/* Run-level error accordion item if message exists or run failed */}
        {runErrorMessage && (
          <AccordionItem
            title={
              <div className={styles.accordionTitleRow}>
                <RunErrorIcon size={20} className={styles.runErrorIcon} />
                <span>{intl.formatMessage(messages.runError)}</span>
              </div>
            }
            open
          >
            <div ref={runErrorRef} className={styles.logContent}>
              <div className={styles.logRow}>
                <div className={styles.displayedLogContent}>{displayedRunError}</div>
                <CopyButton
                  onClick={() => { void navigator.clipboard.writeText(runErrorMessage).catch(() => {}); }}
                  iconDescription={intl.formatMessage(messages.copyToClipboard)}
                  feedback={intl.formatMessage(messages.copied)}
                  feedbackTimeout={2000}
                  autoAlign
                />
              </div>
              {isRunErrorTruncated && (
                <div className={styles.showMoreLink}>
                  <button
                    type="button"
                    className={styles.showMoreButton}
                    onClick={() => {
                      onShowFullLog(runErrorMessage, intl.formatMessage(messages.runError));
                    }}
                  >
                    {intl.formatMessage(messages.showDetailedLogs)}
                  </button>
                </div>
              )}
            </div>
          </AccordionItem>
        )}
        {node_sequence?.map((nodeId) => {
          // Skip non-GUID keys (e.g. "error_logs", "job_stats") — only actual node IDs are GUIDs
          if (!isValidGuid(nodeId)) { return null; }

          const logText = (executionLogs as Record<string, unknown>)[nodeId];
          const fullLog = logText ? String(logText) : '';
          const nodeName = nodeNameMap[nodeId] ?? nodeId;
          const isTruncated = fullLog.length > LOG_PREVIEW_THRESHOLD;
          const displayedLog = isTruncated
            ? `${fullLog.slice(0, LOG_PREVIEW_THRESHOLD)}...`
            : fullLog;

          return (
            <AccordionItem
              key={nodeId}
              data-node-id={nodeId}
              title={
                <div className={styles.accordionTitleRow}>
                  <Document size={16} className={styles.nodeLogIcon} />
                  <span>{nodeName}</span>
                </div>
              }
              open  // all items open by default
            >
              <div
                ref={(el) => { setItemRef(nodeId, el); }}
                className={styles.logContent}
              >
                <div className={styles.logRow}>
                  <div className={styles.displayedLogContent}>{displayedLog}</div>
                  <CopyButton
                    onClick={() => { void navigator.clipboard.writeText(fullLog).catch(() => {}); }}
                    iconDescription={intl.formatMessage(messages.copyToClipboard)}
                    feedback={intl.formatMessage(messages.copied)}
                    feedbackTimeout={2000}
                    autoAlign
                  />
                </div>
                {isTruncated && (
                  <div className={styles.showMoreLink}>
                    <button
                      type="button"
                      className={styles.showMoreButton}
                      onClick={() => {
                        onShowFullLog(fullLog, nodeName);
                      }}
                    >
                      {intl.formatMessage(messages.showDetailedLogs)}
                    </button>
                  </div>
                )}
              </div>
            </AccordionItem>
          );
        })}
      </Accordion>
    </div>
  );
}
