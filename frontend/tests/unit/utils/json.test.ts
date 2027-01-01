import { describe, it, expect } from 'vitest';
import {
  toJsonString,
  isValidJsonObject,
  maskSensitiveJsonValues,
  redactUrlCredentials,
  MASKED_SECRET_VALUE,
} from '@/utils/json';

describe('toJsonString', () => {
  it('returns empty string for undefined', () => {
    expect(toJsonString(undefined)).toBe('');
  });

  it('returns empty string for null', () => {
    expect(toJsonString(null)).toBe('');
  });

  it('converts object to pretty JSON string', () => {
    const obj = { key: 'value', num: 42 };
    const result = toJsonString(obj);
    expect(result).toBe(JSON.stringify(obj, null, 2));
  });

  it('passes string through unchanged', () => {
    expect(toJsonString('hello')).toBe('hello');
  });

  it('converts number to string', () => {
    expect(toJsonString(123)).toBe('123');
  });
});

describe('isValidJsonObject', () => {
  it('returns true for valid object string', () => {
    expect(isValidJsonObject('{"key":"value"}')).toBe(true);
  });

  it('returns true for empty/whitespace string', () => {
    expect(isValidJsonObject('')).toBe(true);
    expect(isValidJsonObject('   ')).toBe(true);
  });

  it('returns false for array string', () => {
    expect(isValidJsonObject('[1,2,3]')).toBe(false);
  });

  it('returns false for string literal', () => {
    expect(isValidJsonObject('"hello"')).toBe(false);
  });

  it('returns false for malformed JSON', () => {
    expect(isValidJsonObject('{invalid}')).toBe(false);
  });

  it('returns false for null JSON', () => {
    expect(isValidJsonObject('null')).toBe(false);
  });
});

describe('redactUrlCredentials', () => {
  it('redacts userinfo in URLs while preserving host and path', () => {
    expect(redactUrlCredentials('https://user:pass@example.com:8443/v1/api')).toBe( // pragma: allowlist secret
      `https://${MASKED_SECRET_VALUE}@example.com:8443/v1/api`
    );
    expect(redactUrlCredentials('postgresql://admin:secret@db.internal:5432/app')).toBe( // pragma: allowlist secret
      `postgresql://${MASKED_SECRET_VALUE}@db.internal:5432/app`
    );
    expect(redactUrlCredentials('https://token-only@example.com')).toBe(
      `https://${MASKED_SECRET_VALUE}@example.com`
    );
  });

  it('preserves vault:// URIs, plain URLs, paths/queries with @, and email addresses', () => {
    expect(redactUrlCredentials('vault://hashicorp/team@org/secret#key')).toBe(
      'vault://hashicorp/team@org/secret#key'
    );
    expect(redactUrlCredentials('https://example.com/users/@alice')).toBe(
      'https://example.com/users/@alice'
    );
    expect(redactUrlCredentials('https://example.com/search?email=a@b.com')).toBe(
      'https://example.com/search?email=a@b.com'
    );
    expect(redactUrlCredentials('user@example.com')).toBe('user@example.com');
  });
});

describe('maskSensitiveJsonValues', () => {
  it('masks camelCase, snake_case, header, bearer, and bare sensitive keys', () => {
    const masked = maskSensitiveJsonValues({
      clientSecret: 'cs-1', // pragma: allowlist secret
      accessKey: 'ak-1', // pragma: allowlist secret
      refreshToken: 'rt-1', // pragma: allowlist secret
      authToken: 'at-1', // pragma: allowlist secret
      apiToken: 'apt-1', // pragma: allowlist secret
      api_token: 'apt-2', // pragma: allowlist secret
      Authorization: 'Bearer abc123', // pragma: allowlist secret
      bearer: 'xyz789', // pragma: allowlist secret
    }) as Record<string, unknown>;

    expect(masked).toEqual({
      clientSecret: MASKED_SECRET_VALUE,
      accessKey: MASKED_SECRET_VALUE,
      refreshToken: MASKED_SECRET_VALUE,
      authToken: MASKED_SECRET_VALUE,
      apiToken: MASKED_SECRET_VALUE,
      api_token: MASKED_SECRET_VALUE,
      Authorization: MASKED_SECRET_VALUE,
      bearer: MASKED_SECRET_VALUE,
    });
  });

  it('masks non-string values and recursively masks all leaves under sensitive objects/arrays', () => {
    const masked = maskSensitiveJsonValues({
      api_key: 12345, // pragma: allowlist secret
      secret_enabled: true, // pragma: allowlist secret
      credentials: {
        value: 'hunter2', // pragma: allowlist secret
        pin: 9999,
        active: true,
        vault_ref: 'vault://hashicorp/app#creds',
        nested: ['raw-entry', ''],
      },
    });

    expect(masked).toEqual({
      api_key: MASKED_SECRET_VALUE,
      secret_enabled: MASKED_SECRET_VALUE,
      credentials: {
        value: MASKED_SECRET_VALUE,
        pin: MASKED_SECRET_VALUE,
        active: MASKED_SECRET_VALUE,
        vault_ref: 'vault://hashicorp/app#creds',
        nested: [MASKED_SECRET_VALUE, ''],
      },
    });
  });

  it('preserves allow-listed harmless keys, vault references, and redacts URL userinfo', () => {
    const masked = maskSensitiveJsonValues({
      max_tokens: 512,
      token_limit: 1024,
      auth_type: 'basic',
      key_prefix: 'docs/',
      tokenizer: 'bert-base',
      api_key: 'vault://providers/openai#key', // pragma: allowlist secret
      endpoint: 'https://user:pass@api.example.com/v1', // pragma: allowlist secret
    });

    expect(masked).toEqual({
      max_tokens: 512,
      token_limit: 1024,
      auth_type: 'basic',
      key_prefix: 'docs/',
      tokenizer: 'bert-base',
      api_key: 'vault://providers/openai#key', // pragma: allowlist secret
      endpoint: `https://${MASKED_SECRET_VALUE}@api.example.com/v1`,
    });
  });
});
