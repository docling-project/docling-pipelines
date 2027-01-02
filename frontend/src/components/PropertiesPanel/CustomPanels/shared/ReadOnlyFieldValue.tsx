/**
 * @file ReadOnlyFieldValue — renders a high-contrast, selectable plain-text or
 * formatted code value beneath a field label when the properties panel is in
 * read-only mode.
 */

import type { JSX } from 'react';
import { redactUrlCredentials } from '@/utils/json';
import styles from './ReadOnlyFieldValue.module.scss';

export const EMPTY_READ_ONLY_VALUE = '-';

export interface ReadOnlyFieldValueProps {
  /** Formatted string, number, or list of display strings. Empty/null/undefined renders "-". */
  value?: string | number | readonly string[] | null;
  /** When true, renders the value in a scrollable, selectable monospace <pre> block. */
  code?: boolean;
  /** Optional DOM id forwarded to the rendered element. */
  id?: string;
}

function formatReadOnlyValue(
  value: string | number | readonly string[] | null | undefined
): string {
  if (value === null || value === undefined) {
    return '';
  }
  if (Array.isArray(value)) {
    const items = value
      .map((item) => redactUrlCredentials(String(item).trim()))
      .filter((item) => item.length > 0);
    return items.join(', ');
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? String(value) : '';
  }
  return redactUrlCredentials(String(value).trim());
}

export function ReadOnlyFieldValue({
  value,
  code = false,
  id,
}: ReadOnlyFieldValueProps): JSX.Element {
  const formatted = formatReadOnlyValue(value);

  if (formatted.length === 0) {
    return (
      <div id={id} className={styles.emptyValue} data-readonly-value="empty">
        {EMPTY_READ_ONLY_VALUE}
      </div>
    );
  }

  if (code) {
    return (
      <pre id={id} className={styles.codeValue} data-readonly-value="code">
        {formatted}
      </pre>
    );
  }

  return (
    <div id={id} className={styles.value} data-readonly-value="text">
      {formatted}
    </div>
  );
}
