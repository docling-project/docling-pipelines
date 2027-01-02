/**
 * @file DocQuality properties panel body.
 *
 * The `doc_quality` operator has no user-configurable attributes.
 */

import type React from 'react';
import { InlineNotification } from '@carbon/react';
import { useIntl } from 'react-intl';
import type { ElyraController } from '@/types';
import { messages } from './DocQuality.messages';
import { usePropertiesPanelReadOnly } from '../../PropertiesPanelContext';
import common from '../../CommonPropertiesPanel.module.scss';

interface DocQualityPanelBodyProps {
  controller: ElyraController;
}

export function DocQualityPanelBody({ controller }: DocQualityPanelBodyProps): React.JSX.Element {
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
