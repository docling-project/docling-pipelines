import type React from 'react';
import { useState } from 'react';
import { Checkbox, Search } from '@carbon/react';
import { useIntl } from 'react-intl';
import { FormModal } from './FormModal';
import { messages } from './documentAssets.messages';
import styles from './AddAssetsModal.module.scss';

interface AddAssetsModalProps {
  readonly title: string;
  /** Items that can still be added. */
  readonly options: Array<{ id: string; name: string }>;
  readonly onAdd: (ids: string[]) => Promise<void>;
  readonly onClose: () => void;
}

/** Dialog that picks document sets for a library, or libraries for a document set. */
export function AddAssetsModal({ title, options, onAdd, onClose }: AddAssetsModalProps): React.JSX.Element {
  const intl = useIntl();
  const [query, setQuery] = useState('');
  const [checkedIds, setCheckedIds] = useState<string[]>([]);

  const visible = options.filter(({ name }) => name.toLowerCase().includes(query.trim().toLowerCase()));
  // After a partly failed request some checked items are no longer options.
  const selectedIds = checkedIds.filter((id) => options.some((option) => option.id === id));

  const toggle = (id: string, checked: boolean): void => {
    setCheckedIds((prev) => (checked ? [...prev, id] : prev.filter((other) => other !== id)));
  };

  return (
    <FormModal
      title={title}
      submitLabel={intl.formatMessage(messages.add)}
      submitDisabled={selectedIds.length === 0}
      onSubmit={() => onAdd(selectedIds)}
      onClose={onClose}
    >
      <Search
        size="lg"
        labelText={intl.formatMessage(messages.search)}
        placeholder={intl.formatMessage(messages.search)}
        value={query}
        onChange={(event) => { setQuery(event.target.value); }}
        data-modal-primary-focus
      />
      {visible.length === 0 ? (
        <p>{intl.formatMessage(options.length === 0 ? messages.nothingToAdd : messages.noMatch)}</p>
      ) : (
        <div role="group" aria-label={title} className={styles.options}>
          {visible.map(({ id, name }) => (
            <Checkbox
              key={id}
              id={`add-${id}`}
              labelText={name}
              checked={checkedIds.includes(id)}
              onChange={(_event, { checked }) => { toggle(id, checked); }}
            />
          ))}
        </div>
      )}
    </FormModal>
  );
}
