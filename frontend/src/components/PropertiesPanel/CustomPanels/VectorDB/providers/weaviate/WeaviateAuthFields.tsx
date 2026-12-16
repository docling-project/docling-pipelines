/**
 * @file Weaviate authentication controls for the VectorDB panel.
 *
 * Stateless: renders the authentication method selector and only the credential
 * inputs of the selected method. A method switch is reported as one complete next
 * `provider_config` with the previous method's credentials removed.
 */

import type React from 'react';
import { useIntl } from 'react-intl';
import { Dropdown } from '@carbon/react';
import type { MessageDescriptor } from 'react-intl';
import { VaultInput } from '@/components/common';
import { ReadOnlyFieldValue } from '../../../shared';
import { messages, weaviateErrorMessages } from '../../VectorDB.messages';
import {
  WEAVIATE_AUTH_TYPES,
  WEAVIATE_AUTH_TYPE_FIELD_ID,
  WEAVIATE_FIELD_IDS,
  getAuthType,
  switchAuthType,
} from './vectordb-weaviate';
import type { WeaviateAuthType, WeaviateFieldsProps } from './vectordb-weaviate';
import common from '../../../../CommonPropertiesPanel.module.scss';

type SelectableAuthType = Exclude<WeaviateAuthType, typeof WEAVIATE_AUTH_TYPES.CLIENT_PASSWORD>;

const AUTH_TYPE_LABELS: Record<SelectableAuthType, MessageDescriptor> = {
  [WEAVIATE_AUTH_TYPES.NONE]: messages.authNone,
  [WEAVIATE_AUTH_TYPES.API_KEY]: messages.weaviateAuthApiKey,
  [WEAVIATE_AUTH_TYPES.BEARER_TOKEN]: messages.weaviateAuthBearerToken,
};
const AUTH_TYPES = Object.keys(AUTH_TYPE_LABELS) as SelectableAuthType[];

export function WeaviateAuthFields({
  config,
  errors,
  onChange,
  readOnly = false,
}: WeaviateFieldsProps): React.JSX.Element {
  const intl = useIntl();
  const authType = getAuthType(config);
  // Keep unsupported stored methods unselected without silently changing the configuration.
  const selectedAuthType = authType === WEAVIATE_AUTH_TYPES.CLIENT_PASSWORD ? null : authType;
  const storedCredentialsInvalid = errors.username !== undefined || errors.password !== undefined;
  const field = selectedAuthType === WEAVIATE_AUTH_TYPES.NONE ? null : selectedAuthType;
  const credential = field ? config[field] : undefined;
  const credentialError = field ? errors[field] : undefined;

  return (
    <div className={common.accordionContent}>
      <div className={common.formField}>
        {readOnly ? (
          <>
            <div className={common.labelWithTooltip}>
              <span>{intl.formatMessage(messages.authMethod)}</span>
            </div>
            <ReadOnlyFieldValue
              id={WEAVIATE_AUTH_TYPE_FIELD_ID}
              value={selectedAuthType ? intl.formatMessage(AUTH_TYPE_LABELS[selectedAuthType]) : ''}
            />
          </>
        ) : (
          <Dropdown
            id={WEAVIATE_AUTH_TYPE_FIELD_ID}
            label={intl.formatMessage(messages.selectMethod)}
            titleText={intl.formatMessage(messages.authMethod)}
            invalid={storedCredentialsInvalid}
            invalidText={intl.formatMessage(messages.weaviateErrorStoredCredentials)}
            items={AUTH_TYPES}
            itemToString={(item: SelectableAuthType | null) =>
              item ? intl.formatMessage(AUTH_TYPE_LABELS[item]) : ''
            }
            selectedItem={selectedAuthType}
            onChange={({ selectedItem }: { selectedItem?: SelectableAuthType | null }) => {
              if (readOnly) { return; }
              if (selectedItem) {
                onChange(switchAuthType(config, selectedItem));
              }
            }}
          />
        )}
      </div>

      {field && (
        <div className={common.formField}>
          <VaultInput
            key={field}
            id={WEAVIATE_FIELD_IDS[field]}
            labelText={intl.formatMessage(AUTH_TYPE_LABELS[field])}
            value={typeof credential === 'string' ? credential : ''}
            readOnly={readOnly}
            onChange={(value: string) => {
              if (readOnly) { return; }
              onChange({ ...config, [field]: value });
            }}
            invalid={credentialError !== undefined}
            invalidText={credentialError ? intl.formatMessage(weaviateErrorMessages[credentialError]) : undefined}
          />
        </div>
      )}
    </div>
  );
}
