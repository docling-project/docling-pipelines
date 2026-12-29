import type React from 'react';
import { useEffect, useState } from 'react';
import {
  Button,
  ComposedModal,
  InlineLoading,
  InlineNotification,
  ModalBody,
  ModalFooter,
  ModalHeader,
} from '@carbon/react';
import { useIntl } from 'react-intl';
import { getApiError } from '@/utils';
import { messages } from './documentAssets.messages';
import styles from './FormModal.module.scss';

interface FormModalProps {
  readonly title: string;
  readonly submitLabel?: string;
  readonly submitDisabled?: boolean;
  /** Resolves when the change is stored. The parent then closes the dialog by no longer rendering it. */
  readonly onSubmit: () => Promise<void>;
  readonly onClose: () => void;
  readonly children: React.ReactNode;
}

/**
 * Dialog around a small form. When `onSubmit` rejects, it stays open with the entries and shows the message of the API.
 * Render it only while it is open, so that every opening starts with fresh state.
 */
export function FormModal({
  title,
  submitLabel,
  submitDisabled = false,
  onSubmit,
  onClose,
  children,
}: FormModalProps): React.JSX.Element {
  const intl = useIntl();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Read while rendering, because Carbon moves the focus into the dialog before our effects run.
  const [opener] = useState(() => document.activeElement);

  useEffect(() => () => {
    if (opener instanceof HTMLElement) { opener.focus(); }
  }, [opener]);

  const handleSubmit = async (): Promise<void> => {
    setSaving(true);
    setError(null);
    try {
      await onSubmit();
    } catch (err) {
      setError(getApiError(err).message ?? intl.formatMessage(messages.requestFailed));
      setSaving(false);
    }
  };

  return (
    <ComposedModal open size="sm" preventCloseOnClickOutside onClose={onClose} aria-label={title}>
      <ModalHeader title={title} buttonOnClick={onClose} />
      <ModalBody>
        <div className={styles.fields}>
          {error && (
            <InlineNotification
              kind="error"
              lowContrast
              hideCloseButton
              title={intl.formatMessage(messages.saveFailedTitle)}
              subtitle={error}
            />
          )}
          {children}
        </div>
      </ModalBody>
      <ModalFooter>
        <Button kind="secondary" disabled={saving} onClick={onClose}>
          {intl.formatMessage(messages.cancel)}
        </Button>
        <Button kind="primary" disabled={saving || submitDisabled} onClick={() => { void handleSubmit(); }}>
          {saving
            ? <InlineLoading description={intl.formatMessage(messages.saving)} />
            : submitLabel ?? intl.formatMessage(messages.save)}
        </Button>
      </ModalFooter>
    </ComposedModal>
  );
}
