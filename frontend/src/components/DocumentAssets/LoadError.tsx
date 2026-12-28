import type React from 'react';
import { Renew } from '@carbon/icons-react';
import { ErrorEmptyState } from '@carbon/ibm-products';
import { useIntl } from 'react-intl';
import { useTheme } from '@/hooks';
import { getApiError } from '@/utils';
import { messages } from './documentAssets.messages';

interface LoadErrorProps {
  readonly error: unknown;
  readonly onRetry: () => void;
}

/** Says why something could not be loaded and offers to try again. */
export function LoadError({ error, onRetry }: LoadErrorProps): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();

  return (
    <ErrorEmptyState
      size="sm"
      illustrationTheme={isDarkMode ? 'dark' : 'light'}
      title={intl.formatMessage(messages.loadFailedTitle)}
      subtitle={getApiError(error).message ?? intl.formatMessage(messages.requestFailed)}
      action={{ text: intl.formatMessage(messages.tryAgain), onClick: onRetry, renderIcon: Renew, kind: 'tertiary' }}
    />
  );
}
