import type React from 'react';
import { IconButton } from '@carbon/react';
import { AddAlt, Edit } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { PermissionTooltip } from '@/components/common';
import { messages } from './documentAssets.messages';

interface EditButtonProps {
  /** Name of the field, as shown in its heading. */
  readonly field: string;
  /** Shows a pencil instead of a plus. */
  readonly hasValue: boolean;
  /** Why the user may not edit the field, or `null`. */
  readonly disabledReason: string | null;
  readonly onClick: () => void;
}

/** Circled plus to add a value, or pencil to change it. */
export function EditButton({ field, hasValue, disabledReason, onClick }: EditButtonProps): React.JSX.Element {
  const intl = useIntl();
  const label = intl.formatMessage(hasValue ? messages.editField : messages.addField, { field: field.toLowerCase() });

  return (
    <PermissionTooltip reason={disabledReason} align="left">
      <IconButton
        kind="ghost"
        size="sm"
        align="left"
        label={label}
        disabled={disabledReason !== null}
        onClick={onClick}
      >
        {hasValue ? <Edit size={20} /> : <AddAlt size={20} />}
      </IconButton>
    </PermissionTooltip>
  );
}
