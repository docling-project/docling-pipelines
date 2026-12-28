import type React from 'react';
import { useState } from 'react';
import { TextArea, TextInput } from '@carbon/react';
import { useIntl } from 'react-intl';
import { FormModal } from './FormModal';
import { messages } from './documentAssets.messages';

interface EditTextModalProps {
  /** Name of the field, as shown in its heading. */
  readonly field: string;
  readonly value: string | null | undefined;
  /** Limit of the API. */
  readonly maxLength: number;
  readonly multiline?: boolean;
  readonly onSave: (value: string) => Promise<void>;
  readonly onClose: () => void;
}

/** Dialog that adds or changes one text. */
export function EditTextModal({
  field,
  value,
  maxLength,
  multiline = true,
  onSave,
  onClose,
}: EditTextModalProps): React.JSX.Element {
  const intl = useIntl();
  const [text, setText] = useState(value ?? '');
  const title = intl.formatMessage(value ? messages.editField : messages.addField, { field: field.toLowerCase() });
  const inputProps = {
    id: 'edit-text',
    labelText: field,
    value: text,
    maxCount: maxLength,
    enableCounter: true,
    'data-modal-primary-focus': true,
  };

  return (
    <FormModal title={title} onSubmit={() => onSave(text.trim())} onClose={onClose}>
      {/* eslint-disable react/jsx-props-no-spreading */}
      {multiline
        ? <TextArea {...inputProps} rows={5} onChange={(event) => { setText(event.target.value); }} />
        : <TextInput {...inputProps} onChange={(event) => { setText(event.target.value); }} />}
      {/* eslint-enable react/jsx-props-no-spreading */}
    </FormModal>
  );
}
