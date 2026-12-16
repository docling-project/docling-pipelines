/**
 * @file Weaviate connection controls for the VectorDB panel.
 *
 * Stateless: renders the connection type selector and the controls of the active
 * connection type from the parsed `provider_config`, and reports each change as a
 * complete next `provider_config` so a switch is a single atomic write. Validation
 * results arrive as an error map; this component only displays them.
 */

import type React from 'react';
import { useIntl } from 'react-intl';
import { Dropdown, TextInput, Toggle } from '@carbon/react';
import type { MessageDescriptor } from 'react-intl';
import { ReadOnlyFieldValue } from '../../../shared';
import { messages, weaviateErrorMessages } from '../../VectorDB.messages';
import {
  WEAVIATE_CONNECTION_TYPES,
  WEAVIATE_DEFAULTS,
  WEAVIATE_FIELD_IDS,
  WEAVIATE_TLS_ALERT_ID,
  applyGrpcOverride,
  getConnectionType,
  getHttpSecure,
  switchConnectionType,
} from './vectordb-weaviate';
import type { WeaviateConnectionType, WeaviateField, WeaviateFieldsProps } from './vectordb-weaviate';
import common from '../../../../CommonPropertiesPanel.module.scss';

const CONNECTION_TYPE_OPTIONS = Object.values(WEAVIATE_CONNECTION_TYPES);

const CONNECTION_TYPE_LABELS: Record<WeaviateConnectionType, MessageDescriptor> = {
  [WEAVIATE_CONNECTION_TYPES.CUSTOM]: messages.weaviateConnectionCustom,
  [WEAVIATE_CONNECTION_TYPES.CLOUD]: messages.weaviateConnectionCloud,
};

/** Selection states of the gRPC TLS dropdown; `inherit` leaves `grpc_secure` unset. */
type GrpcTlsOption = 'inherit' | 'on' | 'off';
const GRPC_TLS_OPTIONS: GrpcTlsOption[] = ['inherit', 'on', 'off'];

const GRPC_TLS_LABELS: Record<GrpcTlsOption, MessageDescriptor> = {
  inherit: messages.weaviateGrpcTlsInherit,
  on: messages.on,
  off: messages.off,
};

/** Only decimal digits become a number; leave other text for validation. */
function parsePort(text: string): number | string {
  return /^\d+$/.test(text.trim()) ? Number(text) : text;
}

export function WeaviateConnectionFields({
  config,
  errors,
  onChange,
  readOnly = false,
}: WeaviateFieldsProps): React.JSX.Element {
  const intl = useIntl();
  const connectionType = getConnectionType(config);
  const savedHost = config['host'];
  const host = savedHost === undefined ? WEAVIATE_DEFAULTS.HOST : typeof savedHost === 'string' ? savedHost : '';

  const errorText = (field: WeaviateField): string | undefined => {
    const code = errors[field];
    return code ? intl.formatMessage(weaviateErrorMessages[code]) : undefined;
  };

  const setField = (key: string, value: unknown): void => {
    if (readOnly) { return; }
    onChange({ ...config, [key]: value });
  };

  const grpcTlsSelection: GrpcTlsOption =
    typeof config['grpc_secure'] !== 'boolean' ? 'inherit' : config['grpc_secure'] ? 'on' : 'off';

  const renderPortInput = (field: 'port' | 'grpc_port', label: MessageDescriptor, fallback: number): React.JSX.Element => (
    <div className={common.formField}>
      {readOnly ? (
        <>
          <div className={common.labelWithTooltip}>
            <span>{intl.formatMessage(label)}</span>
          </div>
          <ReadOnlyFieldValue id={WEAVIATE_FIELD_IDS[field]} value={String(config[field] ?? fallback)} />
        </>
      ) : (
        <TextInput
          id={WEAVIATE_FIELD_IDS[field]}
          labelText={intl.formatMessage(label)}
          value={String(config[field] ?? fallback)}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
            setField(field, parsePort(e.target.value));
          }}
          invalid={errors[field] !== undefined}
          invalidText={errorText(field)}
          placeholder={String(fallback)}
        />
      )}
    </div>
  );

  return (
    <div className={common.accordionContent}>
      <div className={common.formField}>
        {readOnly ? (
          <>
            <div className={common.labelWithTooltip}>
              <span>{intl.formatMessage(messages.weaviateConnectionType)}</span>
            </div>
            <ReadOnlyFieldValue
              id={WEAVIATE_FIELD_IDS.connection_type}
              value={connectionType ? intl.formatMessage(CONNECTION_TYPE_LABELS[connectionType]) : ''}
            />
          </>
        ) : (
          <Dropdown
            id={WEAVIATE_FIELD_IDS.connection_type}
            label={intl.formatMessage(messages.weaviateSelectConnectionType)}
            titleText={intl.formatMessage(messages.weaviateConnectionType)}
            helperText={intl.formatMessage(messages.weaviateConnectionTypeHelper)}
            invalid={errors.connection_type !== undefined}
            invalidText={errorText('connection_type')}
            items={CONNECTION_TYPE_OPTIONS}
            itemToString={(item: WeaviateConnectionType | null) =>
              item ? intl.formatMessage(CONNECTION_TYPE_LABELS[item]) : ''
            }
            selectedItem={connectionType}
            onChange={({ selectedItem }: { selectedItem?: WeaviateConnectionType | null }) => {
              if (readOnly) { return; }
              if (selectedItem) {
                onChange(switchConnectionType(config, selectedItem));
              }
            }}
          />
        )}
      </div>

      {connectionType === WEAVIATE_CONNECTION_TYPES.CLOUD && (
        <div className={common.formField}>
          {readOnly ? (
            <>
              <div className={common.labelWithTooltip}>
                <span>{intl.formatMessage(messages.weaviateClusterUrl)}</span>
              </div>
              <ReadOnlyFieldValue
                id={WEAVIATE_FIELD_IDS.cluster_url}
                value={typeof config['cluster_url'] === 'string' ? config['cluster_url'] : ''}
              />
            </>
          ) : (
            <TextInput
              id={WEAVIATE_FIELD_IDS.cluster_url}
              labelText={intl.formatMessage(messages.weaviateClusterUrl)}
              value={typeof config['cluster_url'] === 'string' ? config['cluster_url'] : ''}
              onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                setField('cluster_url', e.target.value);
              }}
              invalid={errors.cluster_url !== undefined}
              invalidText={errorText('cluster_url')}
              placeholder="https://my-cluster.weaviate.cloud"
            />
          )}
        </div>
      )}

      {connectionType === WEAVIATE_CONNECTION_TYPES.CUSTOM && (
        <>
          <div className={common.formField}>
            {readOnly ? (
              <>
                <div className={common.labelWithTooltip}>
                  <span>{intl.formatMessage(messages.host)}</span>
                </div>
                <ReadOnlyFieldValue id={WEAVIATE_FIELD_IDS.host} value={host} />
              </>
            ) : (
              <TextInput
                id={WEAVIATE_FIELD_IDS.host}
                labelText={intl.formatMessage(messages.host)}
                value={host}
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                  setField('host', e.target.value);
                }}
                invalid={errors.host !== undefined}
                invalidText={errorText('host')}
                placeholder={WEAVIATE_DEFAULTS.HOST}
              />
            )}
          </div>
          {renderPortInput('port', messages.weaviateHttpPort, WEAVIATE_DEFAULTS.PORT)}
          <div className={common.formField}>
            {readOnly ? (
              <>
                <div className={common.labelWithTooltip}>
                  <span>{intl.formatMessage(messages.weaviateHttpTls)}</span>
                </div>
                <ReadOnlyFieldValue
                  id={WEAVIATE_FIELD_IDS.secure}
                  value={getHttpSecure(config) ? intl.formatMessage(messages.on) : intl.formatMessage(messages.off)}
                />
              </>
            ) : (
              <Toggle
                id={WEAVIATE_FIELD_IDS.secure}
                labelText={intl.formatMessage(messages.weaviateHttpTls)}
                labelA={intl.formatMessage(messages.off)}
                labelB={intl.formatMessage(messages.on)}
                toggled={getHttpSecure(config)}
                onToggle={(checked: boolean) => {
                  setField('secure', checked);
                }}
                aria-invalid={errors.secure !== undefined}
                aria-describedby={errors.secure ? WEAVIATE_TLS_ALERT_ID : undefined}
              />
            )}
          </div>
          <div className={common.formField}>
            {readOnly ? (
              <>
                <div className={common.labelWithTooltip}>
                  <span>{intl.formatMessage(messages.weaviateGrpcHost)}</span>
                </div>
                <ReadOnlyFieldValue
                  id={WEAVIATE_FIELD_IDS.grpc_host}
                  value={typeof config['grpc_host'] === 'string' ? config['grpc_host'] : ''}
                />
              </>
            ) : (
              <TextInput
                id={WEAVIATE_FIELD_IDS.grpc_host}
                labelText={intl.formatMessage(messages.weaviateGrpcHost)}
                helperText={intl.formatMessage(messages.weaviateGrpcHostHelper)}
                value={typeof config['grpc_host'] === 'string' ? config['grpc_host'] : ''}
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                  if (readOnly) { return; }
                  onChange(applyGrpcOverride(config, 'grpc_host', e.target.value));
                }}
                invalid={errors.grpc_host !== undefined}
                invalidText={errorText('grpc_host')}
              />
            )}
          </div>
          {renderPortInput('grpc_port', messages.weaviateGrpcPort, WEAVIATE_DEFAULTS.GRPC_PORT)}
          <div className={common.formField}>
            {readOnly ? (
              <>
                <div className={common.labelWithTooltip}>
                  <span>{intl.formatMessage(messages.weaviateGrpcTls)}</span>
                </div>
                <ReadOnlyFieldValue
                  id={WEAVIATE_FIELD_IDS.grpc_secure}
                  value={intl.formatMessage(GRPC_TLS_LABELS[grpcTlsSelection])}
                />
              </>
            ) : (
              <Dropdown
                id={WEAVIATE_FIELD_IDS.grpc_secure}
                label={intl.formatMessage(messages.weaviateSelectGrpcTls)}
                titleText={intl.formatMessage(messages.weaviateGrpcTls)}
                items={GRPC_TLS_OPTIONS}
                itemToString={(item: GrpcTlsOption | null) =>
                  item ? intl.formatMessage(GRPC_TLS_LABELS[item]) : ''
                }
                selectedItem={grpcTlsSelection}
                onChange={({ selectedItem }: { selectedItem?: GrpcTlsOption | null }) => {
                  if (readOnly) { return; }
                  if (selectedItem) {
                    onChange(
                      applyGrpcOverride(config, 'grpc_secure', selectedItem === 'inherit' ? null : selectedItem === 'on')
                    );
                  }
                }}
                invalid={errors.grpc_secure !== undefined}
                invalidText={errorText('grpc_secure')}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
