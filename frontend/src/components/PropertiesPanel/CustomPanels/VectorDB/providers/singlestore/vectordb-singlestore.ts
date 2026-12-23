/**
 * @file SingleStore provider_config helpers for the VectorDB panel.
 *
 * Pure functions (no React, no I/O) that validate the SingleStore connection and
 * credential settings and prepare the configuration sent to flow enrichment. The
 * rules mirror the backend `SingleStoreConfig` model so a configuration that would
 * be rejected at run time is reported before the feature-mapping tearsheet opens.
 *
 * Validation returns error codes, not text; the component maps each code to a
 * localized message.
 */

import { VAULT_PREFIX } from '@/utils/vault';
import { isCompleteVaultReference } from '../weaviate/vectordb-weaviate';

type ProviderConfigRecord = Record<string, unknown>;

export const SINGLESTORE_SSL_MODES = {
  DISABLE: 'disable',
  REQUIRE: 'require',
  VERIFY_CA: 'verify_ca',
  VERIFY_IDENTITY: 'verify_identity',
} as const;

export type SingleStoreSslMode = (typeof SINGLESTORE_SSL_MODES)[keyof typeof SINGLESTORE_SSL_MODES];

/** Values the backend applies when a key is absent; the panel displays the same defaults. */
export const SINGLESTORE_DEFAULTS = {
  HOST: 'localhost',
  PORT: 3306,
  USER: 'root',
  SSL_MODE: SINGLESTORE_SSL_MODES.REQUIRE,
} as const;

const MIN_PORT = 1;
const MAX_PORT = 65535;
const MAX_IDENTIFIER_LENGTH = 64;

/** SQL identifier rule shared with the backend (`IDENTIFIER_REGEX`). */
export const SINGLESTORE_IDENTIFIER_PATTERN = /^[a-zA-Z_][a-zA-Z0-9_]*$/;

/** Characters the backend rejects in a host because they would turn it into a URL. */
const HOST_URL_CHARS = /[/@?]/;

/** Fields that can carry a validation error, in visual order. */
const SINGLESTORE_FIELD_ORDER = [
  'host',
  'port',
  'database',
  'table_name',
  'ssl_mode',
  'ssl_ca',
  'user',
  'password',
] as const;

export type SingleStoreField = (typeof SINGLESTORE_FIELD_ORDER)[number];

/** DOM id of the control behind each field, so a blocked open can move focus to it. */
export const SINGLESTORE_FIELD_IDS: Record<SingleStoreField, string> = {
  host: 'singlestore-host',
  port: 'singlestore-port',
  database: 'singlestore-database',
  table_name: 'singlestore-table-name',
  ssl_mode: 'singlestore-ssl-mode',
  ssl_ca: 'singlestore-ssl-ca',
  user: 'singlestore-user',
  password: 'singlestore-password',  // pragma: allowlist secret
};

export type SingleStoreFieldError =
  | 'required'
  | 'host_invalid'
  | 'port_range'
  | 'identifier_invalid'
  | 'unsupported_ssl_mode'
  | 'vault_reference_incomplete'
  | 'password_requires_tls';

export type SingleStoreErrors = Partial<Record<SingleStoreField, SingleStoreFieldError>>;

export interface SingleStoreFieldsProps {
  /** Parsed saved `provider_config`. */
  config: ProviderConfigRecord;
  /** Errors to display (the parent decides when a field's error becomes visible). */
  errors: SingleStoreErrors;
  /** Receives the complete next `provider_config`. */
  onChange: (next: ProviderConfigRecord) => void;
}

const isBlank = (value: unknown): boolean =>
  value === undefined || value === null || (typeof value === 'string' && value.trim() === '');

/** The SSL mode with the backend default applied and case folded as the backend does; null when unsupported. */
export function getSslMode(config: ProviderConfigRecord): SingleStoreSslMode | null {
  const value = config['ssl_mode'];
  if (value === undefined) { return SINGLESTORE_DEFAULTS.SSL_MODE; }
  const mode = typeof value === 'string' ? value.trim().toLowerCase() : '';
  return (Object.values(SINGLESTORE_SSL_MODES) as string[]).includes(mode) ? (mode as SingleStoreSslMode) : null;
}

function validateIdentifier(value: unknown): SingleStoreFieldError | null {
  if (isBlank(value)) { return 'required'; }
  if (typeof value !== 'string' || value.length > MAX_IDENTIFIER_LENGTH || !SINGLESTORE_IDENTIFIER_PATTERN.test(value)) {
    return 'identifier_invalid';
  }
  return null;
}

function validatePort(value: unknown): SingleStoreFieldError | null {
  if (value === undefined || value === null) { return null; }
  if (typeof value === 'number' && Number.isInteger(value) && value >= MIN_PORT && value <= MAX_PORT) {
    return null;
  }
  return isBlank(value) ? 'required' : 'port_range';
}

/**
 * Validate a SingleStore `provider_config`.
 *
 * Absent connection keys are valid when the backend supplies a default (host, port, user,
 * ssl_mode); a key that is present but blank or out of range is not. `database` and
 * `table_name` have no default and are always required.
 */
export function validateSingleStoreConfig(config: ProviderConfigRecord): SingleStoreErrors {
  const errors: SingleStoreErrors = {};

  const { host, user, password } = config;
  if (host !== undefined && (typeof host !== 'string' || isBlank(host))) {
    errors.host = 'required';
  } else if (typeof host === 'string' && (host.trim() !== host || HOST_URL_CHARS.test(host))) {
    errors.host = 'host_invalid';
  }

  const portError = validatePort(config['port']);
  if (portError) { errors.port = portError; }

  const databaseError = validateIdentifier(config['database']);
  if (databaseError) { errors.database = databaseError; }
  const tableError = validateIdentifier(config['table_name']);
  if (tableError) { errors.table_name = tableError; }

  if (user !== undefined && (typeof user !== 'string' || isBlank(user))) { errors.user = 'required'; }

  if (typeof password === 'string' && password.includes(VAULT_PREFIX) && !isCompleteVaultReference(password)) {
    errors.password = 'vault_reference_incomplete';  // pragma: allowlist secret
  }

  const sslMode = getSslMode(config);
  if (sslMode === null) {
    errors.ssl_mode = 'unsupported_ssl_mode';
  } else if (sslMode === SINGLESTORE_SSL_MODES.DISABLE && !isBlank(password)) {
    // Credentials must not be sent over an unencrypted connection.
    errors.ssl_mode = 'password_requires_tls';
  }

  return errors;
}

/** The first field with an error, in visual order, or null when the configuration is valid. */
export function firstInvalidField(errors: SingleStoreErrors): SingleStoreField | null {
  return SINGLESTORE_FIELD_ORDER.find((field) => errors[field] !== undefined) ?? null;
}

/** True when the field lives in the Authentication section rather than the Connection section. */
export function isAuthenticationField(field: SingleStoreField): boolean {
  return field === 'user' || field === 'password';
}

/** Keys whose edit reveals the plaintext-credentials error. */
const TLS_ERROR_TRIGGERS = ['ssl_mode', 'password'] as const;

/** Keys whose value differs between two configurations. */
export function changedKeys(previous: ProviderConfigRecord, next: ProviderConfigRecord): string[] {
  const keys = new Set([...Object.keys(previous), ...Object.keys(next)]);
  return [...keys].filter((key) => previous[key] !== next[key]);
}

/**
 * Errors to display: a field's error shows once the user has edited it (or, for the
 * plaintext-credentials rule, the SSL mode or the password), or once an open attempt
 * has been blocked.
 */
export function visibleErrors(
  errors: SingleStoreErrors,
  touched: ReadonlySet<string>,
  attempted: boolean
): SingleStoreErrors {
  if (attempted) { return errors; }
  const visible: SingleStoreErrors = {};
  for (const field of SINGLESTORE_FIELD_ORDER) {
    const error = errors[field];
    if (error === undefined) { continue; }
    const triggers: readonly string[] = error === 'password_requires_tls' ? TLS_ERROR_TRIGGERS : [field];
    if (triggers.some((key) => touched.has(key))) { visible[field] = error; }
  }
  return visible;
}

/**
 * Configuration sent to flow enrichment: the displayed defaults merged under the saved
 * values. Index-creation settings (`advancedOnlyKeys`) only matter when writing, so they
 * are omitted.
 */
export function buildEnrichmentConfig(
  saved: ProviderConfigRecord,
  advancedOnlyKeys: readonly string[]
): ProviderConfigRecord {
  const merged: ProviderConfigRecord = {
    host: SINGLESTORE_DEFAULTS.HOST,
    port: SINGLESTORE_DEFAULTS.PORT,
    user: SINGLESTORE_DEFAULTS.USER,
    ssl_mode: SINGLESTORE_DEFAULTS.SSL_MODE,
    ...saved,
  };
  const omitted = new Set(advancedOnlyKeys);
  return Object.fromEntries(Object.entries(merged).filter(([key]) => !omitted.has(key)));
}
