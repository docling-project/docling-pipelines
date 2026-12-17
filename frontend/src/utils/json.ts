
import { isVaultReference } from './vault';

const MASKED_SECRET_VALUE = '••••••••';

const SENSITIVE_JSON_KEY_PATTERN =
  /(?:^|[-_])(?:api[-_]?key|password|passwd|passphrase|secret|private[-_]?key|access[-_]?key|client[-_]?secret|auth[-_]?token|access[-_]?token|refresh[-_]?token|bearer[-_]?token|id[-_]?token|session[-_]?token)(?:$|[-_])|^(?:token|credentials)$/i;

/**
 * Recursively clones a JSON-compatible value and masks non-empty, non-vault
 * string values for sensitive keys (e.g. `api_key`, `password`, `secret`, `token`)
 * as `••••••••`. Vault references (`vault://...`) are preserved in plain text.
 */
export const maskSensitiveJsonValues = (value: unknown): unknown => {
  if (Array.isArray(value)) {
    return value.map((item) => maskSensitiveJsonValues(item));
  }
  if (value !== null && typeof value === 'object') {
    const result: Record<string, unknown> = {};
    for (const [key, entry] of Object.entries(value as Record<string, unknown>)) {
      if (typeof entry === 'string' && SENSITIVE_JSON_KEY_PATTERN.test(key)) {
        const trimmed = entry.trim();
        result[key] = trimmed.length > 0 && !isVaultReference(trimmed) ? MASKED_SECRET_VALUE : entry;
      } else {
        result[key] = maskSensitiveJsonValues(entry);
      }
    }
    return result;
  }
  return value;
};

/**
 * Converts a stored property value (object, string, or nullish)
 * to a display string for TextArea.
 */
export const toJsonString = (value: unknown): string => {
  if (value === undefined || value === null) { return ''; }
  if (typeof value === 'object') { return JSON.stringify(value, null, 2); }
  return String(value);
};

export const isValidJsonObject = (value: string): boolean => {
  if (!value.trim()) {
    return true;
  }

  try {
    const parsed: unknown = JSON.parse(value);

    return (
      typeof parsed === 'object' &&
      parsed !== null &&
      !Array.isArray(parsed)
    );
  } catch {
    return false;
  }
};
