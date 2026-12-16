/**
 * @file De-duplicator operator configuration panel body.
 *
 * The `ededup` operator has no user-configurable attributes — it automatically
 * removes exact duplicate documents based on a content hash. This panel renders
 * an informational message explaining that behaviour.
 */

import type React from 'react';
import { InlineNotification } from '@carbon/react';
import { useIntl } from 'react-intl';
import type { ElyraController } from '@/types';
import { messages } from './Ededup.messages';
import { usePropertiesPanelReadOnly } from '../../PropertiesPanelContext';
import common from '../../CommonPropertiesPanel.module.scss';

interface EdedupPanelBodyProps {
  controller: ElyraController;
}

export function EdedupPanelBody({ controller }: EdedupPanelBodyProps): React.JSX.Element {
  const intl = useIntl();
  const { readOnly } = usePropertiesPanelReadOnly(controller);

  if (readOnly) {
    return (
      <div className={common.infoNoticeText}>
        <p className={common.infoNoticeTitle}>{intl.formatMessage(messages.title)}</p>
        <p className={common.infoNoticeSubtitle}>{intl.formatMessage(messages.subtitle)}</p>
      </div>
    );
  }

  return (
    <InlineNotification
      kind="info"
      title={intl.formatMessage(messages.title)}
      subtitle={intl.formatMessage(messages.subtitle)}
      lowContrast
      hideCloseButton
    />
  );
}
