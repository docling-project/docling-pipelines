import type React from 'react';
import { type ErrorInfo } from 'react';
import { ErrorEmptyState } from '@carbon/ibm-products';
import { Renew } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { useTheme } from '@/hooks';
import { messages } from './ErrorBoundary.messages';
import styles from './ErrorBoundary.module.scss';

/** Props passed from ErrorBoundary to the default fallback UI. */
interface ErrorFallbackProps {
  message: string | undefined;
  errorInfo: ErrorInfo | null;
  onReset: () => void;
}

/**
 * Functional component so it can call useTheme() for illustrationTheme.
 * Rendered by ErrorBoundary when no custom fallback is provided.
 */
export function ErrorFallback({ message, errorInfo, onReset }: ErrorFallbackProps): React.JSX.Element {
  const { isDarkMode } = useTheme();
  const intl = useIntl();
  return (
    <div className={styles.errorContainer}>
      <ErrorEmptyState
        illustrationTheme={isDarkMode ? 'dark' : 'light'}
        title={intl.formatMessage(messages.title)}
        subtitle={message ?? intl.formatMessage(messages.unexpectedError)}
        action={{
          text: intl.formatMessage(messages.tryAgain),
          onClick: onReset,
          renderIcon: Renew,
          kind: 'tertiary',
        }}
      />
      {import.meta.env.DEV && errorInfo && (
        <details className={styles.errorDetails}>
          <summary>{intl.formatMessage(messages.errorDetails)}</summary>
          <pre className={styles.errorStack}>
            {errorInfo.componentStack}
          </pre>
        </details>
      )}
    </div>
  );
}
