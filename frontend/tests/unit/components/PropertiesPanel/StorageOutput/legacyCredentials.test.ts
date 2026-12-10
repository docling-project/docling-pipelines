import { describe, it, expect } from 'vitest';
import {
  hasLegacyCredentials,
  hasStringCredentials,
  migrateLegacyCredentials,
  removeStringCredentials,
} from '@/components/PropertiesPanel/CustomPanels/StorageOutput/legacyCredentials';

describe('hasLegacyCredentials', () => {
  it('is true only for a non-empty credentials object', () => {
    expect(hasLegacyCredentials({ credentials: { access_key: 'AK' } })).toBe(true);
    expect(hasLegacyCredentials({ credentials: {} })).toBe(false);
    expect(hasLegacyCredentials({ credentials: 'vault://hashicorp/x' })).toBe(false);
    expect(hasLegacyCredentials({ provider: 's3' })).toBe(false);
    expect(hasLegacyCredentials(undefined)).toBe(false);
  });
});

describe('hasStringCredentials', () => {
  it('is true only for a non-empty string credentials value', () => {
    expect(hasStringCredentials({ credentials: 'vault://hashicorp/x' })).toBe(true);
    expect(hasStringCredentials({ credentials: '   ' })).toBe(false);
    expect(hasStringCredentials({ credentials: { secret_key: 'vault://hashicorp/x#k' } })).toBe(false); // pragma: allowlist secret
    expect(hasStringCredentials({ provider: 's3' })).toBe(false);
    expect(hasStringCredentials(undefined)).toBe(false);
  });
});

describe('removeStringCredentials', () => {
  it('removes a string credentials key and keeps the rest', () => {
    const result = removeStringCredentials({
      provider: 's3',
      provider_config: { bucket: 'b' },
      credentials: 'vault://hashicorp/x',
    });

    expect(result).toEqual({ provider: 's3', provider_config: { bucket: 'b' } });
  });

  it.each([
    ['object credentials', { provider: 's3', credentials: { access_key: 'AK' } }],
    ['no credentials', { provider: 's3' }],
    ['blank string', { provider: 's3', credentials: '  ' }],
  ])('returns null when there is no string to remove: %s', (_label, config) => {
    expect(removeStringCredentials(config)).toBeNull();
  });
});

describe('migrateLegacyCredentials', () => {
  it.each([
    ['no credentials block', { provider: 's3', provider_config: { bucket: 'b' } }],
    ['empty credentials', { provider: 's3', provider_config: {}, credentials: {} }],
    ['string credentials (whole-object vault reference)', { provider: 's3', provider_config: {}, credentials: 'vault://hashicorp/x' }],
  ])('returns null when there is nothing to migrate: %s', (_label, config) => {
    expect(migrateLegacyCredentials(config)).toBeNull();
  });

  it('copies credentials into provider_config and removes the credentials key', () => {
    const result = migrateLegacyCredentials({
      provider: 's3',
      provider_config: { bucket: 'b' },
      credentials: { access_key: 'AK', secret_key: 'SK' }, // pragma: allowlist secret
    });

    expect(result).toEqual({
      provider: 's3',
      provider_config: { bucket: 'b', access_key: 'AK', secret_key: 'SK' }, // pragma: allowlist secret
    });
  });

  it('lets credentials win over provider_config when both have a real value', () => {
    const result = migrateLegacyCredentials({
      provider: 's3',
      provider_config: { access_key: 'from-provider-config' },
      credentials: { access_key: 'from-credentials' },
    });

    expect(result?.provider_config).toEqual({ access_key: 'from-credentials' });
  });

  it.each([null, undefined, '', '   '])(
    'does not let a blank credentials value (%j) override or add a provider_config value',
    (blank) => {
      const result = migrateLegacyCredentials({
        provider: 's3',
        provider_config: { access_key: 'keep-me' },
        credentials: { access_key: blank, secret_key: blank, bucket: 'b' },
      });

      expect(result?.provider_config).toEqual({ access_key: 'keep-me', bucket: 'b' });
    }
  );

  it('copies per-key vault references unchanged', () => {
    const ref = 'vault://hashicorp/docpipe/s3#secret_key'; // pragma: allowlist secret
    const result = migrateLegacyCredentials({
      provider: 's3',
      provider_config: {},
      credentials: { secret_key: ref }, // pragma: allowlist secret
    });

    expect(result?.provider_config).toEqual({ secret_key: ref }); // pragma: allowlist secret
  });

  it('overrides null values seeded in provider_config', () => {
    const result = migrateLegacyCredentials({
      provider: 'google_drive',
      provider_config: { service_account_json_path: null },
      credentials: { service_account_json_path: '/sa.json' },
    });

    expect(result?.provider_config).toEqual({ service_account_json_path: '/sa.json' });
  });

  it('renames the legacy box credentials_json_path to credentials_path', () => {
    const result = migrateLegacyCredentials({
      provider: 'box',
      provider_config: { folder_id: '0' },
      credentials: { credentials_json_path: '/box.json' },
    });

    expect(result?.provider_config).toEqual({ folder_id: '0', credentials_path: '/box.json' });
  });
});
