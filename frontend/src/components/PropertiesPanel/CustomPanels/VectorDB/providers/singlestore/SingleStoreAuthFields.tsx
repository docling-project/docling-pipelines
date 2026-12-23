/**
 * @file SingleStore credential controls for the VectorDB panel.
 *
 * Stateless: renders the user and the password (a Vault-capable input) from the parsed
 * `provider_config` and reports each change as a complete next `provider_config`.
 */

import type React from 'react';
import { useIntl } from 'react-intl';
import { TextInput } from '@carbon/react';
import { VaultInput } from '@/components/common';
import { messages, singlestoreErrorMessages } from '../../VectorDB.messages';
import { SINGLESTORE_DEFAULTS, SINGLESTORE_FIELD_IDS } from './vectordb-singlestore';
import type { SingleStoreFieldsProps } from './vectordb-singlestore';
import common from '../../../../CommonPropertiesPanel.module.scss';

export function SingleStoreAuthFields({
  config,
  errors,
  onChange,
}: SingleStoreFieldsProps): React.JSX.Element {
  const intl = useIntl();
  const { user, password } = config;
  // The plaintext-credentials error is raised on the SSL mode; repeat it here so it is visible with Connection collapsed.
  const passwordError =
    errors.password ?? (errors.ssl_mode === 'password_requires_tls' ? errors.ssl_mode : undefined);

  return (
    <div className={common.accordionContent}>
      <div className={common.formField}>
        <TextInput
          id={SINGLESTORE_FIELD_IDS.user}
          labelText={intl.formatMessage(messages.username)}
          value={user === undefined ? SINGLESTORE_DEFAULTS.USER : typeof user === 'string' ? user : ''}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
            onChange({ ...config, user: e.target.value });
          }}
          invalid={errors.user !== undefined}
          invalidText={errors.user ? intl.formatMessage(singlestoreErrorMessages[errors.user]) : undefined}
          placeholder={SINGLESTORE_DEFAULTS.USER}
        />
      </div>
      <div className={common.formField}>
        <VaultInput
          id={SINGLESTORE_FIELD_IDS.password}
          labelText={intl.formatMessage(messages.password)}
          value={typeof password === 'string' ? password : ''}  // pragma: allowlist secret
          onChange={(value: string) => {
            const { password: _previous, ...rest } = config;
            onChange(value === '' ? rest : { ...rest, password: value });
          }}
          invalid={passwordError !== undefined}
          invalidText={passwordError ? intl.formatMessage(singlestoreErrorMessages[passwordError]) : undefined}
        />
      </div>
    </div>
  );
}
