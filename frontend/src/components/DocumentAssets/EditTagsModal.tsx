import type React from 'react';
import { useState } from 'react';
import { useIntl } from 'react-intl';
import { TagInput } from '@/components/common';
import { FormModal } from './FormModal';
import { messages } from './documentAssets.messages';

interface EditTagsModalProps {
  readonly tags: string[];
  readonly onSave: (tags: string[]) => Promise<void>;
  readonly onClose: () => void;
}

/** Dialog that adds and removes tags. */
export function EditTagsModal({ tags: savedTags, onSave, onClose }: EditTagsModalProps): React.JSX.Element {
  const intl = useIntl();
  const [tags, setTags] = useState(savedTags);
  const field = intl.formatMessage(messages.tags);
  const title = savedTags.length > 0 ? messages.editField : messages.addField;

  return (
    <FormModal
      title={intl.formatMessage(title, { field: field.toLowerCase() })}
      onSubmit={() => onSave(tags)}
      onClose={onClose}
    >
      <TagInput
        id="edit-tags"
        tags={tags}
        onChange={setTags}
        labelText={field}
        placeholder={intl.formatMessage(messages.tagsPlaceholder)}
        helperText={intl.formatMessage(messages.tagsHelper)}
      />
    </FormModal>
  );
}
