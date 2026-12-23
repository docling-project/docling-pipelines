/**
 * @file SingleStore connection controls for the VectorDB panel.
 *
 * Stateless: renders host, port, database, table name, SSL mode and CA bundle path from
 * the parsed `provider_config`, and reports each change as a complete next
 * `provider_config`. Validation results arrive as an error map; this component only
 * displays them.
 */

import type React from 'react';
import { useIntl } from 'react-intl';
import { Dropdown, TextInput } from '@carbon/react';
import type { MessageDescriptor } from 'react-intl';
import { messages, singlestoreErrorMessages } from '../../VectorDB.messages';
import {
  SINGLESTORE_DEFAULTS,
  SINGLESTORE_FIELD_IDS,
  SINGLESTORE_SSL_MODES,
  getSslMode,
} from './vectordb-singlestore';
import type { SingleStoreField, SingleStoreFieldsProps, SingleStoreSslMode } from './vectordb-singlestore';
import common from '../../../../CommonPropertiesPanel.module.scss';

const SSL_MODE_OPTIONS = Object.values(SINGLESTORE_SSL_MODES);

const SSL_MODE_LABELS: Record<SingleStoreSslMode, MessageDescriptor> = {
  [SINGLESTORE_SSL_MODES.DISABLE]: messages.singlestoreSslModeDisable,
  [SINGLESTORE_SSL_MODES.REQUIRE]: messages.singlestoreSslModeRequire,
  [SINGLESTORE_SSL_MODES.VERIFY_CA]: messages.singlestoreSslModeVerifyCa,
  [SINGLESTORE_SSL_MODES.VERIFY_IDENTITY]: messages.singlestoreSslModeVerifyIdentity,
};

/** Only decimal digits become a number; leave other text for validation. */
function parsePort(text: string): number | string {
  return /^\d+$/.test(text.trim()) ? Number(text) : text;
}

function textValue(value: unknown, fallback = ''): string {
  if (value === undefined) { return fallback; }
  return typeof value === 'string' ? value : '';
}

export function SingleStoreConnectionFields({
  config,
  errors,
  onChange,
}: SingleStoreFieldsProps): React.JSX.Element {
  const intl = useIntl();

  const errorText = (field: SingleStoreField): string | undefined => {
    const code = errors[field];
    return code ? intl.formatMessage(singlestoreErrorMessages[code]) : undefined;
  };

  const setField = (key: string, value: unknown): void => {
    onChange({ ...config, [key]: value });
  };

  const renderTextField = (
    field: 'host' | 'database' | 'table_name',
    label: MessageDescriptor,
    options: { fallback?: string; helper?: MessageDescriptor; placeholder?: string } = {}
  ): React.JSX.Element => (
    <div className={common.formField}>
      <TextInput
        id={SINGLESTORE_FIELD_IDS[field]}
        labelText={intl.formatMessage(label)}
        helperText={options.helper ? intl.formatMessage(options.helper) : undefined}
        value={textValue(config[field], options.fallback)}
        onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
          setField(field, e.target.value);
        }}
        invalid={errors[field] !== undefined}
        invalidText={errorText(field)}
        placeholder={options.placeholder}
      />
    </div>
  );

  return (
    <div className={common.accordionContent}>
      {renderTextField('host', messages.host, {
        fallback: SINGLESTORE_DEFAULTS.HOST,
        placeholder: SINGLESTORE_DEFAULTS.HOST,
      })}
      <div className={common.formField}>
        <TextInput
          id={SINGLESTORE_FIELD_IDS.port}
          labelText={intl.formatMessage(messages.port)}
          value={String(config['port'] ?? SINGLESTORE_DEFAULTS.PORT)}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
            setField('port', parsePort(e.target.value));
          }}
          invalid={errors.port !== undefined}
          invalidText={errorText('port')}
          placeholder={String(SINGLESTORE_DEFAULTS.PORT)}
        />
      </div>
      {renderTextField('database', messages.singlestoreDatabase, { helper: messages.singlestoreDatabaseHelper })}
      {renderTextField('table_name', messages.singlestoreTableName, {
        helper: messages.singlestoreTableNameHelper,
        placeholder: 'docpipe_chunks',
      })}
      <div className={common.formField}>
        <Dropdown
          id={SINGLESTORE_FIELD_IDS.ssl_mode}
          label={intl.formatMessage(messages.singlestoreSelectSslMode)}
          titleText={intl.formatMessage(messages.singlestoreSslMode)}
          invalid={errors.ssl_mode !== undefined}
          invalidText={errorText('ssl_mode')}
          items={SSL_MODE_OPTIONS}
          itemToString={(item: SingleStoreSslMode | null) =>
            item ? intl.formatMessage(SSL_MODE_LABELS[item]) : ''
          }
          selectedItem={getSslMode(config)}
          onChange={({ selectedItem }: { selectedItem?: SingleStoreSslMode | null }) => {
            if (selectedItem) {
              setField('ssl_mode', selectedItem);
            }
          }}
        />
      </div>
      <div className={common.formField}>
        <TextInput
          id={SINGLESTORE_FIELD_IDS.ssl_ca}
          labelText={intl.formatMessage(messages.singlestoreSslCa)}
          helperText={intl.formatMessage(messages.singlestoreSslCaHelper)}
          value={textValue(config['ssl_ca'])}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
            const { ssl_ca: _previous, ...rest } = config;
            onChange(e.target.value === '' ? rest : { ...rest, ssl_ca: e.target.value });
          }}
          invalid={errors.ssl_ca !== undefined}
          invalidText={errorText('ssl_ca')}
        />
      </div>
    </div>
  );
}
