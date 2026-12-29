import type React from 'react';
import { useIntl } from 'react-intl';
import { EditButton } from './EditButton';
import { messages } from './documentAssets.messages';
import styles from './ValueCard.module.scss';

interface ValueCardProps {
  readonly title: string;
  readonly value: string | null | undefined;
  /** Leave out for a value that cannot be edited here. */
  readonly onEdit?: () => void;
  readonly editDisabledReason?: string | null;
}

/** Card with a title above a divider and one value, or a note that there is none. */
export function ValueCard({ title, value, onEdit, editDisabledReason = null }: ValueCardProps): React.JSX.Element {
  const intl = useIntl();
  const hasValue = Boolean(value);

  return (
    <div className={styles.card}>
      <div className={styles.header}>
        <h3 className={styles.title}>{title}</h3>
        {onEdit && (
          <EditButton field={title} hasValue={hasValue} disabledReason={editDisabledReason} onClick={onEdit} />
        )}
      </div>
      <p className={hasValue ? styles.value : styles.empty}>
        {hasValue ? value : intl.formatMessage(messages.emptyField, { field: title.toLowerCase() })}
      </p>
    </div>
  );
}

/** Two cards per row. The last one takes the whole row when it would stand alone. */
export function ValueCardGrid({ children }: { readonly children: React.ReactNode }): React.JSX.Element {
  return <div className={styles.grid}>{children}</div>;
}
