import type React from 'react';
import { IconButton } from '@carbon/react';
import { Close } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { EditButton } from './EditButton';
import { TagList } from './TagList';
import { messages } from './documentAssets.messages';
import styles from './AssetPanel.module.scss';

export interface AssetPanelEntry {
  readonly label: string;
  readonly value: React.ReactNode;
}

interface AssetPanelProps {
  readonly assetType: string;
  readonly description: string | null | undefined;
  /** Size, counts and the like, one per line. */
  readonly details: AssetPanelEntry[];
  /** Further headings below the details. */
  readonly sections?: Array<{ readonly title: string; readonly content: React.ReactNode }>;
  readonly tags: string[];
  /** Who created or changed the asset, and when. */
  readonly history: AssetPanelEntry[];
  /** Why the user may not edit the asset, or `null`. */
  readonly editDisabledReason: string | null;
  readonly onEditDescription: () => void;
  readonly onEditTags: () => void;
  readonly onClose: () => void;
}

/** One "Label: value" line per entry. */
export function EntryList({ entries }: { readonly entries: AssetPanelEntry[] }): React.JSX.Element {
  return (
    <dl className={styles.entries}>
      {entries.map(({ label, value }) => (
        <div key={label}>
          <dt>{label}:</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** "About this asset" panel at the right of the library and document set pages. */
export function AssetPanel({
  assetType,
  description,
  details,
  sections = [],
  tags,
  history,
  editDisabledReason,
  onEditDescription,
  onEditTags,
  onClose,
}: AssetPanelProps): React.JSX.Element {
  const intl = useIntl();
  const descriptionLabel = intl.formatMessage(messages.description);
  const tagsLabel = intl.formatMessage(messages.tags);
  const hasDescription = Boolean(description);
  const emptyText = (field: string): string =>
    intl.formatMessage(messages.emptyField, { field: field.toLowerCase() });

  return (
    <aside className={styles.panel} aria-label={intl.formatMessage(messages.panelTitle)}>
      <div className={styles.close}>
        <IconButton kind="ghost" size="sm" align="left" label={intl.formatMessage(messages.closePanel)} onClick={onClose}>
          <Close size={20} />
        </IconButton>
      </div>
      <h2 className={styles.title}>{intl.formatMessage(messages.panelTitle)}</h2>

      <section className={styles.section}>
        <h3>{intl.formatMessage(messages.assetType)}</h3>
        <p>{assetType}</p>
      </section>

      <section className={styles.section}>
        <div className={styles.editableHeader}>
          <h3>{descriptionLabel}</h3>
          <EditButton
            field={descriptionLabel}
            hasValue={hasDescription}
            disabledReason={editDisabledReason}
            onClick={onEditDescription}
          />
        </div>
        <p className={styles.description}>{hasDescription ? description : emptyText(descriptionLabel)}</p>
      </section>

      <section className={styles.section}>
        <h3>{intl.formatMessage(messages.assetDetails)}</h3>
        <EntryList entries={details} />
      </section>

      {sections.map(({ title, content }) => (
        <section key={title} className={styles.section}>
          <h3>{title}</h3>
          {content}
        </section>
      ))}

      <hr className={styles.divider} />

      <section className={styles.section}>
        <div className={styles.editableHeader}>
          <h3>{tagsLabel}</h3>
          <EditButton
            field={tagsLabel}
            hasValue={tags.length > 0}
            disabledReason={editDisabledReason}
            onClick={onEditTags}
          />
        </div>
        {tags.length > 0 ? <TagList tags={tags} /> : <p>{emptyText(tagsLabel)}</p>}
      </section>

      <dl className={styles.history}>
        {history.map(({ label, value }) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}
