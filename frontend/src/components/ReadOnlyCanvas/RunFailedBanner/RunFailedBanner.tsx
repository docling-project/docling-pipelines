/**
 * @fileoverview Run-level failure banner shown under the run status panel.
 * Visible only when the run failed (Failed or CompletedWithErrors) AND job_stats.message
 * is not empty, so "View" never leads to an empty Run error section.
 */

import type { JSX } from 'react';
import { ActionableNotification } from '@carbon/react';
import { useIntl } from 'react-intl';
import { isRunFailureStatus } from '@/constants/jobRunStatus';
import type { JobStats } from '@/types';
import { messages } from './RunFailedBanner.messages';

interface RunFailedBannerProps {
  jobStats: JobStats | null | undefined;
  onView: () => void;
  className?: string;
}

export function RunFailedBanner({ jobStats, onView, className }: RunFailedBannerProps): JSX.Element | null {
  const intl = useIntl();
  const hasRunErrorMessage = (jobStats?.message ?? '').trim().length > 0;

  if (!isRunFailureStatus(jobStats?.status) || !hasRunErrorMessage) { return null; }

  return (
    <ActionableNotification
      kind="error"
      inline
      lowContrast
      hideCloseButton
      // "alert" (not the default "alertdialog") so the banner does not take keyboard focus on mount
      role="alert"
      title={intl.formatMessage(messages.title)}
      subtitle={intl.formatMessage(messages.subtitle)}
      actionButtonLabel={intl.formatMessage(messages.view)}
      onActionButtonClick={onView}
      className={className}
    />
  );
}
