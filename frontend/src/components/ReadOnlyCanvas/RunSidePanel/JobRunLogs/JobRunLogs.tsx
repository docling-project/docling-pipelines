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

import { useMemo, useEffect, useRef, useCallback, type JSX, type Ref } from 'react';
import { Accordion, AccordionItem, Button, CopyButton, InlineNotification } from '@carbon/react';
import { Document, Download } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import type { JobRunStatusResponse } from '@/types';
import { isRunFailureStatus } from '@/constants/jobRunStatus';
import { LOG_SCROLL_DELAY_MS, LOG_PREVIEW_THRESHOLD } from '@/constants/runSidePanel';
import { getRunErrorMessage } from '@/lib/helpers';
import { RunErrorIcon } from './RunErrorIcon';
import { messages } from './JobRunLogs.messages';
import styles from './JobRunLogs.module.scss';

interface JobRunLogsProps {
  executionLogs: JobRunStatusResponse;
  selectedNodeId: string | null;
  /** Changes each time the user asks to jump to the Run error section; 0 = no request. */
  runErrorScrollToken?: number;
  /** Called once the requested scroll to the Run error section has happened, so the request is not replayed. */
  onRunErrorScrolled?: () => void;
  onShowFullLog: (log: string, title: string) => void;
  onDownloadLogs?: () => void;
}

const GUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const isValidGuid = (str: string): boolean => GUID_REGEX.test(str);

export function JobRunLogs({
  executionLogs,
  selectedNodeId,
  runErrorScrollToken = 0,
  onRunErrorScrolled,
  onShowFullLog,
  onDownloadLogs,
}: JobRunLogsProps): JSX.Element {
  const intl = useIntl();
  const { node_sequence, job_stats } = executionLogs;
  const isFailedNoSequence =
    (!node_sequence || node_sequence.length === 0) && isRunFailureStatus(job_stats?.status);

  const runErrorMessage = useMemo(() => getRunErrorMessage(executionLogs), [executionLogs]);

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

  // Ref to the Run error accordion content, used to scroll its accordion item into view
  const runErrorRef = useRef<HTMLDivElement | null>(null);

  // Read inside the selected-node effect without re-running it when the request is consumed.
  // Synced in an effect (not during render); it must stay declared before the selected-node effect
  const runErrorScrollPendingRef = useRef(false);
  useEffect(() => {
    runErrorScrollPendingRef.current = runErrorScrollToken > 0;
  }, [runErrorScrollToken]);

  // Scroll to the Run error accordion when the user clicks "View" on the failure banner,
  // then report it so the request is consumed once
  useEffect(() => {
    if (runErrorScrollToken === 0) { return; }
    const timer = setTimeout(() => {
      // Scroll the accordion item (header included), not just its body
      runErrorRef.current?.closest('li')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
      onRunErrorScrolled?.();
    }, LOG_SCROLL_DELAY_MS);
    return () => { clearTimeout(timer); };
  }, [runErrorScrollToken, onRunErrorScrolled]);

  // Auto-scroll to the selected node's accordion item
  useEffect(() => {
    // A pending "View" request (Run error) takes priority over the selected node
    if (!selectedNodeId || runErrorScrollPendingRef.current) { return; }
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
  }, [selectedNodeId, executionLogs]);

  const downloadLogButton = onDownloadLogs && (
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
  );

  const runErrorItem = runErrorMessage && (
    <RunErrorItem
      message={runErrorMessage}
      contentRef={runErrorRef}
      onShowFullLog={onShowFullLog}
    />
  );

  // Failed run with no per-node logs — show error notification + job_stats.message
  if (isFailedNoSequence) {
    return (
      <div className={styles.logsContainer}>
        {downloadLogButton}
        <InlineNotification
          kind="error"
          title={intl.formatMessage(messages.errorTitle)}
          subtitle={intl.formatMessage(messages.errorSubtitle)}
          lowContrast
          hideCloseButton
          className={styles.inlineNotification}
        />
        {runErrorItem && <Accordion>{runErrorItem}</Accordion>}
      </div>
    );
  }

  return (
    <div className={styles.logsContainer}>
      {downloadLogButton}

      <Accordion>
        {/* Run-level error accordion item, only when an error message exists */}
        {runErrorItem}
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

interface RunErrorItemProps {
  message: string;
  contentRef: Ref<HTMLDivElement>;
  onShowFullLog: (log: string, title: string) => void;
}

/** Collapsible "Run error" accordion item with copy button and "Show detailed logs" for long messages. */
function RunErrorItem({ message, contentRef, onShowFullLog }: RunErrorItemProps): JSX.Element {
  const intl = useIntl();
  const isTruncated = message.length > LOG_PREVIEW_THRESHOLD;
  const displayed = isTruncated ? `${message.slice(0, LOG_PREVIEW_THRESHOLD)}...` : message;

  return (
    <AccordionItem
      title={
        <div className={styles.accordionTitleRow}>
          <RunErrorIcon size={20} className={styles.runErrorIcon} />
          <span>{intl.formatMessage(messages.runError)}</span>
        </div>
      }
      open
    >
      <div ref={contentRef} className={styles.logContent}>
        <div className={styles.logRow}>
          <div className={styles.displayedLogContent}>{displayed}</div>
          <CopyButton
            onClick={() => { void navigator.clipboard.writeText(message).catch(() => {}); }}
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
              onClick={() => { onShowFullLog(message, intl.formatMessage(messages.runError)); }}
            >
              {intl.formatMessage(messages.showDetailedLogs)}
            </button>
          </div>
        )}
      </div>
    </AccordionItem>
  );
}
