import type React from 'react';
import { IconButton } from '@carbon/react';
import { Close, Maximize, Minimize } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { messages } from './documentAssets.messages';
import styles from './SidePanel.module.scss';

interface SidePanelProps {
  readonly title: string;
  readonly onClose: () => void;
  readonly wide?: boolean;
  /** Keeps the content alive while the panel is out of sight. */
  readonly hidden?: boolean;
  /** Whether the panel fills the page. The page hides the content beside it. */
  readonly expanded?: boolean;
  /** Adds a button that switches `expanded`. */
  readonly onToggleExpanded?: () => void;
  readonly children: React.ReactNode;
}

/** Panel at the right of the library and document set pages. */
export function SidePanel({
  title,
  onClose,
  wide = false,
  hidden = false,
  expanded = false,
  onToggleExpanded,
  children,
}: SidePanelProps): React.JSX.Element {
  const intl = useIntl();
  return (
    <aside
      className={[styles.panel, wide && styles.wide, expanded && styles.expanded].filter(Boolean).join(' ')}
      aria-label={title}
      hidden={hidden}
    >
      <div className={styles.header}>
        <h2>{title}</h2>
        {onToggleExpanded && (
          <IconButton
            kind="ghost"
            size="sm"
            align="left"
            className={styles.expandButton}
            label={intl.formatMessage(expanded ? messages.collapsePanel : messages.expandPanel)}
            onClick={onToggleExpanded}
          >
            {expanded ? <Minimize size={20} /> : <Maximize size={20} />}
          </IconButton>
        )}
        <IconButton kind="ghost" size="sm" align="left" label={intl.formatMessage(messages.closePanel)} onClick={onClose}>
          <Close size={20} />
        </IconButton>
      </div>
      <div className={styles.body}>{children}</div>
    </aside>
  );
}
