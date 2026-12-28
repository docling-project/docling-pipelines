import type React from 'react';
import { useState } from 'react';
import { TextArea, TextInput } from '@carbon/react';
import { useIntl } from 'react-intl';
import { documentAssetMessages, FormModal, LIBRARY_LIMITS } from '@/components/DocumentAssets';
import { createDocumentLibrary } from '@/services/api';
import type { DocumentLibrary } from '@/types';
import { messages } from './DocumentLibrariesTab.messages';

// The rule of the API: 3 to 128 characters.
const NAME_PATTERN = /^[a-zA-Z][a-zA-Z0-9_ ]{2,127}$/;

interface CreateLibraryModalProps {
  /** Project that the new library belongs to. */
  readonly projectId: string;
  readonly onCreated: (library: DocumentLibrary) => void;
  readonly onClose: () => void;
}

export function CreateLibraryModal({ projectId, onCreated, onClose }: CreateLibraryModalProps): React.JSX.Element {
  const intl = useIntl();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [purpose, setPurpose] = useState('');

  const trimmedName = name.trim();
  const nameValid = NAME_PATTERN.test(trimmedName);

  const handleSubmit = async (): Promise<void> => {
    onCreated(await createDocumentLibrary({
      container_id: projectId,
      name: trimmedName,
      ...(description.trim() && { description: description.trim() }),
      ...(purpose.trim() && { purpose: purpose.trim() }),
    }));
  };

  return (
    <FormModal
      title={intl.formatMessage(messages.createTitle)}
      submitLabel={intl.formatMessage(messages.create)}
      submitDisabled={!nameValid}
      onSubmit={handleSubmit}
      onClose={onClose}
    >
      <TextInput
        id="library-name"
        labelText={intl.formatMessage(documentAssetMessages.columnName)}
        helperText={intl.formatMessage(messages.nameRules)}
        invalid={name !== '' && !nameValid}
        invalidText={intl.formatMessage(messages.nameRules)}
        value={name}
        onChange={(event) => { setName(event.target.value); }}
        data-modal-primary-focus
      />
      <TextArea
        id="library-description"
        labelText={intl.formatMessage(documentAssetMessages.description)}
        rows={3}
        enableCounter
        maxCount={LIBRARY_LIMITS.description}
        value={description}
        onChange={(event) => { setDescription(event.target.value); }}
      />
      <TextArea
        id="library-purpose"
        labelText={intl.formatMessage(documentAssetMessages.purpose)}
        rows={3}
        enableCounter
        maxCount={LIBRARY_LIMITS.purpose}
        value={purpose}
        onChange={(event) => { setPurpose(event.target.value); }}
      />
    </FormModal>
  );
}
