/**
 * @file Weaviate provider_config helpers for the VectorDB panel.
 *
 * Pure functions (no React, no I/O) that validate the Weaviate connection and
 * authentication settings, switch between connection types and authentication
 * methods, and prepare the configuration sent to flow enrichment. The rules mirror
 * the backend `WeaviateConfig` model so a configuration that would be rejected at
 * run time is reported before the feature-mapping tearsheet opens.
 *
 * Validation returns error codes, not text; the component maps each code to a
 * localized message.
 */

import { VAULT_PREFIX } from '@/utils/vault';
import { VECTORDB_PROVIDERS, getProviderConfig } from '../../constants';

type ProviderConfigRecord = Record<string, unknown>;

export const WEAVIATE_CONNECTION_TYPES = {
  CUSTOM: 'custom',
  CLOUD: 'cloud',
} as const;

export const WEAVIATE_AUTH_TYPES = {
  NONE: 'none',
  API_KEY: 'api_key',
  BEARER_TOKEN: 'bearer_token',
  CLIENT_PASSWORD: 'client_password',
} as const;

export type WeaviateConnectionType =
  (typeof WEAVIATE_CONNECTION_TYPES)[keyof typeof WEAVIATE_CONNECTION_TYPES];
export type WeaviateAuthType = (typeof WEAVIATE_AUTH_TYPES)[keyof typeof WEAVIATE_AUTH_TYPES];

/** Values the backend applies when a key is absent; the panel displays the same defaults. */
export const WEAVIATE_DEFAULTS = {
  HOST: 'localhost',
  PORT: 8080,
  GRPC_PORT: 50051,
  SECURE: false,
} as const;

const MIN_PORT = 1;
const MAX_PORT = 65535;
const MAX_REFERENCE_LENGTH = 1024;

/** Keys that only apply to a custom endpoint. */
const CUSTOM_ENDPOINT_KEYS = ['host', 'port', 'secure', 'grpc_host', 'grpc_port', 'grpc_secure'] as const;
/** Keys that only apply to a Weaviate Cloud connection. */
const CLOUD_KEYS = ['cluster_url'] as const;
/** Credential keys of every authentication method. */
const CREDENTIAL_KEYS = ['api_key', 'bearer_token', 'username', 'password'] as const;
type WeaviateCredentialKey = (typeof CREDENTIAL_KEYS)[number];

/** Credential keys required by each authentication method. */
const REQUIRED_CREDENTIALS: Record<WeaviateAuthType, readonly WeaviateCredentialKey[]> = {
  [WEAVIATE_AUTH_TYPES.NONE]: [],
  [WEAVIATE_AUTH_TYPES.API_KEY]: ['api_key'],
  [WEAVIATE_AUTH_TYPES.BEARER_TOKEN]: ['bearer_token'],
  [WEAVIATE_AUTH_TYPES.CLIENT_PASSWORD]: ['username', 'password'],
};

/** Fields that can carry a validation error, in visual order. */
const WEAVIATE_FIELD_ORDER = [
  'connection_type',
  'host',
  'port',
  'secure',
  'grpc_host',
  'grpc_port',
  'grpc_secure',
  'cluster_url',
  'api_key',
  'bearer_token',
  'username',
  'password',
] as const;

export type WeaviateField = (typeof WEAVIATE_FIELD_ORDER)[number];

export const WEAVIATE_AUTH_TYPE_FIELD_ID = 'weaviate-auth-type';
export const WEAVIATE_TLS_ALERT_ID = 'weaviate-tls-alert';

/** DOM id of the control behind each field, so a blocked open can move focus to it. */
export const WEAVIATE_FIELD_IDS: Record<WeaviateField, string> = {
  connection_type: 'weaviate-connection-type',
  host: 'weaviate-host',
  port: 'weaviate-port',
  secure: 'weaviate-secure',
  grpc_host: 'weaviate-grpc-host',
  grpc_port: 'weaviate-grpc-port',
  grpc_secure: 'weaviate-grpc-secure',
  cluster_url: 'weaviate-cluster-url',
  api_key: 'weaviate-api-key',
  bearer_token: 'weaviate-bearer-token',
  // Backend-only credentials have no inputs in the UI; direct users to the selector.
  username: WEAVIATE_AUTH_TYPE_FIELD_ID,
  password: WEAVIATE_AUTH_TYPE_FIELD_ID,
};

export type WeaviateFieldError =
  | 'unsupported_connection_type'
  | 'required'
  | 'endpoint_whitespace'
  | 'port_range'
  | 'vault_reference_incomplete'
  | 'tls_required';

export type WeaviateErrors = Partial<Record<WeaviateField, WeaviateFieldError>>;

export interface WeaviateFieldsProps {
  /** Parsed saved `provider_config`. */
  config: ProviderConfigRecord;
  /** Errors to display (the parent decides when a field's error becomes visible). */
  errors: WeaviateErrors;
  /** Receives the complete next `provider_config`. */
  onChange: (next: ProviderConfigRecord) => void;
  /** When true, all inputs are disabled and edits are ignored. */
  readOnly?: boolean;
}

const isBlank = (value: unknown): boolean =>
  value === undefined || value === null || (typeof value === 'string' && value.trim() === '');

const hasSurroundingWhitespace = (value: unknown): boolean =>
  typeof value === 'string' && value.trim() !== value;

export function getConnectionType(config: ProviderConfigRecord): WeaviateConnectionType | null {
  const value = config['connection_type'];
  if (value === undefined || value === WEAVIATE_CONNECTION_TYPES.CUSTOM) {
    return WEAVIATE_CONNECTION_TYPES.CUSTOM;
  }
  return value === WEAVIATE_CONNECTION_TYPES.CLOUD ? value : null;
}

export function getAuthType(config: ProviderConfigRecord): WeaviateAuthType {
  const value = config['auth_type'];
  return Object.values(WEAVIATE_AUTH_TYPES).includes(value as WeaviateAuthType)
    ? (value as WeaviateAuthType)
    : WEAVIATE_AUTH_TYPES.NONE;
}

/** HTTP TLS setting with the backend default applied. */
export function getHttpSecure(config: ProviderConfigRecord): boolean {
  return typeof config['secure'] === 'boolean' ? config['secure'] : WEAVIATE_DEFAULTS.SECURE;
}

/** gRPC TLS setting: the explicit value, else the HTTP setting (backend inheritance). */
function getEffectiveGrpcSecure(config: ProviderConfigRecord): boolean {
  return typeof config['grpc_secure'] === 'boolean' ? config['grpc_secure'] : getHttpSecure(config);
}

function validatePort(config: ProviderConfigRecord, key: 'port' | 'grpc_port'): WeaviateFieldError | null {
  const value = config[key];
  if (value === undefined || value === null) { return null; }
  if (typeof value === 'number' && Number.isInteger(value) && value >= MIN_PORT && value <= MAX_PORT) {
    return null;
  }
  return isBlank(value) ? 'required' : 'port_range';
}

/** Whitespace or a control character anywhere in a reference (the backend rejects both). */
const UNSAFE_REFERENCE_CHAR = /[\p{White_Space}\p{Cc}]/u;

/**
 * A vault reference needs a non-empty `<provider>/<path>` after the prefix and, when a
 * `#<key>` fragment is present, a non-empty key. The path is validated separately from the
 * fragment and must have no empty, `.` or `..` segments. Whitespace and control characters
 * are rejected everywhere (mirrors the backend `parse_reference`).
 */
function isCompleteVaultReference(value: string): boolean {
  if (!value.startsWith(VAULT_PREFIX) || value.includes(VAULT_PREFIX, VAULT_PREFIX.length)) { return false; }
  // Count Unicode code points, as Python's len() does, rather than UTF-16 code units.
  if (Array.from(value).length > MAX_REFERENCE_LENGTH || UNSAFE_REFERENCE_CHAR.test(value)) { return false; }
  const [body = '', ...fragments] = value.slice(VAULT_PREFIX.length).split('#');
  if (fragments.length > 1 || (fragments.length === 1 && fragments[0] === '')) { return false; }
  const separator = body.indexOf('/');
  if (separator <= 0) { return false; }
  return body
    .slice(separator + 1)
    .split('/')
    .every((segment) => segment !== '' && segment !== '.' && segment !== '..');
}

function validateCredential(config: ProviderConfigRecord, key: WeaviateCredentialKey): WeaviateFieldError | null {
  const value = config[key];
  if (isBlank(value)) { return 'required'; }
  if (typeof value === 'string' && value.includes(VAULT_PREFIX) && !isCompleteVaultReference(value)) {
    return 'vault_reference_incomplete';
  }
  return null;
}

/**
 * Validate a Weaviate `provider_config`.
 *
 * Absent connection keys are valid because the backend supplies defaults; a key that
 * is present but blank or out of range is not.
 */
export function validateWeaviateConfig(config: ProviderConfigRecord): WeaviateErrors {
  const errors: WeaviateErrors = {};
  const connectionType = getConnectionType(config);

  if (connectionType === null) {
    errors.connection_type = 'unsupported_connection_type';
  } else if (connectionType === WEAVIATE_CONNECTION_TYPES.CUSTOM) {
    const { host } = config;
    if (host !== undefined && (typeof host !== 'string' || isBlank(host))) {
      errors.host = 'required';
    } else if (hasSurroundingWhitespace(host)) {
      errors.host = 'endpoint_whitespace';
    }
    if (hasSurroundingWhitespace(config['grpc_host'])) { errors.grpc_host = 'endpoint_whitespace'; }
    const portError = validatePort(config, 'port');
    if (portError) { errors.port = portError; }
    const grpcPortError = validatePort(config, 'grpc_port');
    if (grpcPortError) { errors.grpc_port = grpcPortError; }
  } else if (isBlank(config['cluster_url'])) {
    errors.cluster_url = 'required';
  } else if (hasSurroundingWhitespace(config['cluster_url'])) {
    errors.cluster_url = 'endpoint_whitespace';
  }

  const authType = getAuthType(config);
  for (const key of REQUIRED_CREDENTIALS[authType]) {
    const credentialError = validateCredential(config, key);
    if (credentialError) { errors[key] = credentialError; }
  }

  // Cloud connections are always TLS.
  if (connectionType === WEAVIATE_CONNECTION_TYPES.CUSTOM && authType !== WEAVIATE_AUTH_TYPES.NONE) {
    if (!getHttpSecure(config)) { errors.secure = 'tls_required'; }
    if (!getEffectiveGrpcSecure(config)) { errors.grpc_secure = 'tls_required'; }
  }

  return errors;
}

/** The first field with an error, in visual order, or null when the configuration is valid. */
export function firstInvalidField(errors: WeaviateErrors): WeaviateField | null {
  return WEAVIATE_FIELD_ORDER.find((field) => errors[field] !== undefined) ?? null;
}

/** True when the field lives in the Authentication section rather than the Connection section. */
export function isAuthenticationField(field: WeaviateField): boolean {
  return (CREDENTIAL_KEYS as readonly string[]).includes(field);
}

/** True when the authenticated-plaintext rule is violated (the TLS alert is shown). */
export function hasTlsError(errors: WeaviateErrors): boolean {
  return errors.secure === 'tls_required' || errors.grpc_secure === 'tls_required';
}

/** Keys whose edit reveals a TLS error. */
const TLS_ERROR_TRIGGERS = ['secure', 'grpc_secure', 'auth_type'] as const;

/** Keys whose value differs between two configurations. */
export function changedKeys(previous: ProviderConfigRecord, next: ProviderConfigRecord): string[] {
  const keys = new Set([...Object.keys(previous), ...Object.keys(next)]);
  return [...keys].filter((key) => previous[key] !== next[key]);
}

/**
 * Errors to display: a field's error shows once the user has edited it (or, for the TLS
 * rule, the TLS or authentication setting), or once an open attempt has been blocked.
 */
export function visibleErrors(
  errors: WeaviateErrors,
  touched: ReadonlySet<string>,
  attempted: boolean
): WeaviateErrors {
  if (attempted) { return errors; }
  const visible: WeaviateErrors = {};
  for (const field of WEAVIATE_FIELD_ORDER) {
    const error = errors[field];
    if (error === undefined) { continue; }
    const triggers: readonly string[] = error === 'tls_required' ? TLS_ERROR_TRIGGERS : [field];
    if (triggers.some((key) => touched.has(key))) { visible[field] = error; }
  }
  return visible;
}

function omitKeys(config: ProviderConfigRecord, keys: readonly string[]): ProviderConfigRecord {
  const removed = new Set(keys);
  return Object.fromEntries(Object.entries(config).filter(([key]) => !removed.has(key)));
}

/** Switch connection type: drop the other mode's keys and write `connection_type` in one result. */
export function switchConnectionType(
  config: ProviderConfigRecord,
  type: WeaviateConnectionType
): ProviderConfigRecord {
  const inactive = type === WEAVIATE_CONNECTION_TYPES.CLOUD ? CUSTOM_ENDPOINT_KEYS : CLOUD_KEYS;
  return { ...omitKeys(config, inactive), connection_type: type };
}

/** Switch authentication method: drop every credential and write `auth_type` in one result. */
export function switchAuthType(
  config: ProviderConfigRecord,
  type: WeaviateAuthType
): ProviderConfigRecord {
  return { ...omitKeys(config, CREDENTIAL_KEYS), auth_type: type };
}

/**
 * Set or clear a gRPC override. An empty host, or a `null` TLS value ("Same as HTTP"),
 * deletes the key so the backend inherits the HTTP value instead of freezing it.
 */
export function applyGrpcOverride(
  config: ProviderConfigRecord,
  key: 'grpc_host' | 'grpc_secure',
  value: string | boolean | null
): ProviderConfigRecord {
  if (value === null || (typeof value === 'string' && value.trim() === '')) {
    return omitKeys(config, [key]);
  }
  return { ...config, [key]: value };
}

/**
 * Configuration sent to flow enrichment: the displayed defaults merged under the saved
 * values, without inherited gRPC fields that the user left unset and without the
 * index-creation settings (`advancedOnlyKeys`), which only matter when writing.
 */
export function buildEnrichmentConfig(saved: ProviderConfigRecord): ProviderConfigRecord {
  const connectionType = getConnectionType(saved);
  const defaults: ProviderConfigRecord =
    connectionType === WEAVIATE_CONNECTION_TYPES.CUSTOM
      ? {
          connection_type: connectionType,
          host: WEAVIATE_DEFAULTS.HOST,
          port: WEAVIATE_DEFAULTS.PORT,
          secure: WEAVIATE_DEFAULTS.SECURE,
        }
      : { connection_type: connectionType };

  const merged = { ...defaults, ...saved };
  const unsetInherited = ['grpc_host', 'grpc_secure'].filter((key) => isBlank(merged[key]));
  const { advancedOnlyKeys } = getProviderConfig(VECTORDB_PROVIDERS.WEAVIATE);
  return omitKeys(merged, [...unsetInherited, ...advancedOnlyKeys]);
}
