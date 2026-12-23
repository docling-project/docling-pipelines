import { describe, it, expect } from 'vitest';
import {
  buildEnrichmentConfig,
  changedKeys,
  firstInvalidField,
  getSslMode,
  isAuthenticationField,
  validateSingleStoreConfig,
  visibleErrors,
} from '@/components/PropertiesPanel/CustomPanels/VectorDB/providers/singlestore';

const VALID = { database: 'docs', table_name: 'chunks' };

describe('validateSingleStoreConfig', () => {
  it('accepts a minimal configuration because the backend supplies host, port, user and ssl_mode', () => {
    expect(validateSingleStoreConfig(VALID)).toEqual({});
  });

  it('requires database and table_name', () => {
    expect(validateSingleStoreConfig({})).toEqual({ database: 'required', table_name: 'required' });
    expect(validateSingleStoreConfig({ database: '  ', table_name: '' })).toEqual({
      database: 'required',
      table_name: 'required',
    });
  });

  it.each(['1docs', 'my-db', 'a b', 'x'.repeat(65), 'db;drop'])('rejects the identifier %s', (name) => {
    expect(validateSingleStoreConfig({ database: name, table_name: name })).toEqual({
      database: 'identifier_invalid',
      table_name: 'identifier_invalid',
    });
  });

  it('accepts a 64 character identifier and a leading underscore', () => {
    expect(validateSingleStoreConfig({ database: 'x'.repeat(64), table_name: '_t1' })).toEqual({});
  });

  it.each([0, 65536, 3.5, 'abc', -1])('rejects the port %s', (port) => {
    expect(validateSingleStoreConfig({ ...VALID, port })).toEqual({ port: 'port_range' });
  });

  it('reports a blank port as required and accepts the bounds', () => {
    expect(validateSingleStoreConfig({ ...VALID, port: '' })).toEqual({ port: 'required' });
    expect(validateSingleStoreConfig({ ...VALID, port: 1 })).toEqual({});
    expect(validateSingleStoreConfig({ ...VALID, port: 65535 })).toEqual({});
  });

  it('rejects a blank host, a padded host and URL syntax', () => {
    expect(validateSingleStoreConfig({ ...VALID, host: '' })).toEqual({ host: 'required' });
    expect(validateSingleStoreConfig({ ...VALID, host: ' db' })).toEqual({ host: 'host_invalid' });
    expect(validateSingleStoreConfig({ ...VALID, host: 'user@db' })).toEqual({ host: 'host_invalid' });
    expect(validateSingleStoreConfig({ ...VALID, host: 'http://db' })).toEqual({ host: 'host_invalid' });
  });

  it('rejects a blank user but not an absent one', () => {
    expect(validateSingleStoreConfig({ ...VALID, user: '' })).toEqual({ user: 'required' });
    expect(validateSingleStoreConfig({ ...VALID })).toEqual({});
  });

  it('rejects a password with ssl_mode disable on the SSL mode field', () => {
    expect(validateSingleStoreConfig({ ...VALID, ssl_mode: 'disable', password: 'secret' })).toEqual({  // pragma: allowlist secret
      ssl_mode: 'password_requires_tls',
    });
  });

  it('allows ssl_mode disable without a password and a password with any other mode', () => {
    expect(validateSingleStoreConfig({ ...VALID, ssl_mode: 'disable' })).toEqual({});
    expect(validateSingleStoreConfig({ ...VALID, ssl_mode: 'disable', password: '' })).toEqual({});
    expect(validateSingleStoreConfig({ ...VALID, ssl_mode: 'verify_ca', password: 'secret' })).toEqual({});  // pragma: allowlist secret
    expect(validateSingleStoreConfig({ ...VALID, password: 'secret' })).toEqual({});
  });

  it('folds the SSL mode case as the backend does and rejects unknown modes', () => {
    expect(validateSingleStoreConfig({ ...VALID, ssl_mode: 'VERIFY_CA' })).toEqual({});
    expect(validateSingleStoreConfig({ ...VALID, ssl_mode: 'DISABLE', password: 'p' })).toEqual({
      ssl_mode: 'password_requires_tls',
    });
    expect(validateSingleStoreConfig({ ...VALID, ssl_mode: 'prefer' })).toEqual({
      ssl_mode: 'unsupported_ssl_mode',
    });
  });

  it('accepts a complete vault reference and rejects an incomplete one', () => {
    expect(validateSingleStoreConfig({ ...VALID, password: 'vault://provider/path#key' })).toEqual({});  // pragma: allowlist secret
    expect(validateSingleStoreConfig({ ...VALID, password: 'vault://provider/' })).toEqual({  // pragma: allowlist secret
      password: 'vault_reference_incomplete',  // pragma: allowlist secret
    });
  });
});

describe('getSslMode', () => {
  it('defaults to require', () => {
    expect(getSslMode({})).toBe('require');
  });

  it('returns null for an unsupported value', () => {
    expect(getSslMode({ ssl_mode: 3 })).toBeNull();
  });
});

describe('firstInvalidField and isAuthenticationField', () => {
  it('returns the first field in visual order', () => {
    expect(firstInvalidField({ password: 'vault_reference_incomplete', port: 'port_range' })).toBe('port');  // pragma: allowlist secret
    expect(firstInvalidField({})).toBeNull();
  });

  it('puts only user and password in the Authentication section', () => {
    expect(isAuthenticationField('user')).toBe(true);
    expect(isAuthenticationField('password')).toBe(true);
    expect(isAuthenticationField('ssl_mode')).toBe(false);
    expect(isAuthenticationField('database')).toBe(false);
  });
});

describe('visibleErrors', () => {
  const errors = { database: 'required', ssl_mode: 'password_requires_tls' } as const;

  it('shows nothing before the user edits a field or an open is blocked', () => {
    expect(visibleErrors(errors, new Set(), false)).toEqual({});
  });

  it('shows a field error once that field is touched', () => {
    expect(visibleErrors(errors, new Set(['database']), false)).toEqual({ database: 'required' });
  });

  it('shows the plaintext-credentials error when either the password or the SSL mode is touched', () => {
    expect(visibleErrors(errors, new Set(['password']), false)).toEqual({ ssl_mode: 'password_requires_tls' });
    expect(visibleErrors(errors, new Set(['ssl_mode']), false)).toEqual({ ssl_mode: 'password_requires_tls' });
  });

  it('shows every error after a blocked open', () => {
    expect(visibleErrors(errors, new Set(), true)).toEqual(errors);
  });
});

describe('changedKeys', () => {
  it('lists added, removed and changed keys', () => {
    expect(changedKeys({ a: 1, b: 2 }, { b: 3, c: 4 }).sort()).toEqual(['a', 'b', 'c']);
    expect(changedKeys({ a: 1 }, { a: 1 })).toEqual([]);
  });
});

describe('buildEnrichmentConfig', () => {
  it('merges the displayed defaults under the saved values', () => {
    expect(buildEnrichmentConfig({ database: 'docs', port: 3307 }, [])).toEqual({
      host: 'localhost',
      port: 3307,
      user: 'root',
      ssl_mode: 'require',
      database: 'docs',
    });
  });

  it('omits the index-creation keys', () => {
    expect(buildEnrichmentConfig({ database: 'docs', index_type: 'flat' }, ['index_type'])).not.toHaveProperty(
      'index_type'
    );
  });
});
