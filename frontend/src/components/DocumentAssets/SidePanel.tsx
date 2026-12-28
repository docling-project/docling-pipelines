import type React from 'react';
import { IconButton } from '@carbon/react';
import { Close } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { messages } from './documentAssets.messages';
import styles from './SidePanel.module.scss';

interface SidePanelProps {
  readonly title: string;
  readonly onClose: () => void;
  readonly wide?: boolean;
  /** Keeps the content alive while the panel is out of sight. */
  readonly hidden?: boolean;
  readonly children: React.ReactNode;
}

/** Panel at the right of the library and document set pages. */
export function SidePanel({ title, onClose, wide = false, hidden = false, children }: SidePanelProps): React.JSX.Element {
  const intl = useIntl();
  return (
    <aside className={wide ? `${styles.panel} ${styles.wide}` : styles.panel} aria-label={title} hidden={hidden}>
      <div className={styles.header}>
        <h2>{title}</h2>
        <IconButton kind="ghost" size="sm" align="left" label={intl.formatMessage(messages.closePanel)} onClick={onClose}>
          <Close size={20} />
        </IconButton>
      </div>
      <div className={styles.body}>{children}</div>
    </aside>
  );
}
