
import { isVaultReference } from './vault';

export const MASKED_SECRET_VALUE = '••••••••';

/**
 * Deny-by-default pattern matching JSON keys that may hold credentials or secrets
 * (including camelCase, snake_case, kebab-case, and bare names such as
 * `Authorization` or `bearer`).
 */
const SENSITIVE_JSON_KEY_PATTERN =
  /key|secret|token|password|passwd|passphrase|auth|credential|bearer/i;

/**
 * Explicit allow-list for known non-secret configuration keys whose names contain
 * a sensitive substring (e.g. `max_tokens`, `token_limit`, `auth_type`).
 */
const NON_SENSITIVE_JSON_KEY_PATTERN =
  /^(?:max(?:_(?:new|input))?_tokens|maxTokens|maxNewTokens|maxInputTokens|token_?(?:limit|count)|tokenLimit|tokenCount|tokenizer|docling_tokenizer|tokenization|auth_?(?:type|method)|authType|authMethod|key_?prefix|keyPrefix|s3_key_prefix|keywords?|keyword_?(?:count|counts|only))$/i;

/**
 * Matches URL authority userinfo (`scheme://userinfo@`) so embedded credentials
 * can be redacted in read-only text displays without modifying `vault://` URIs
 * or `@` symbols in URL paths, queries, or email addresses.
 */
const URL_USERINFO_PATTERN = /([a-zA-Z][a-zA-Z0-9+.-]*:\/\/)([^/?#\s]+)@/g;

const isSensitiveJsonKey = (key: string): boolean =>
  SENSITIVE_JSON_KEY_PATTERN.test(key) && !NON_SENSITIVE_JSON_KEY_PATTERN.test(key);

/**
 * Redacts embedded credentials (`user:pass@` or `token@`) in any URL within the
 * given string while preserving `vault://` URIs, plain URLs, and email addresses.
 */
export const redactUrlCredentials = (value: string): string =>
  value.replace(URL_USERINFO_PATTERN, (match, scheme: string) => {
    if (scheme.toLowerCase() === 'vault://') {
      return match;
    }
    return `${scheme}${MASKED_SECRET_VALUE}@`;
  });

/**
 * Recursively clones a JSON-compatible value for read-only display:
 * - Masks non-empty, non-vault values under sensitive keys (strings, numbers,
 *   booleans, and all leaf values beneath sensitive objects/arrays such as
 *   `credentials: { value: "..." }`) as `••••••••`.
 * - Preserves `vault://...` references in plain text.
 * - Redacts URL userinfo credentials (`https://<user>:<pass>@host`) in string leaves.
 */
export const maskSensitiveJsonValues = (value: unknown, forceMask = false): unknown => {
  if (value === null || value === undefined) {
    return value;
  }
  if (Array.isArray(value)) {
    return value.map((item) => maskSensitiveJsonValues(item, forceMask));
  }
  if (typeof value === 'object') {
    const result: Record<string, unknown> = {};
    for (const [key, entry] of Object.entries(value as Record<string, unknown>)) {
      const shouldMaskEntry = forceMask || isSensitiveJsonKey(key);
      result[key] = maskSensitiveJsonValues(entry, shouldMaskEntry);
    }
    return result;
  }
  if (typeof value === 'string') {
    if (forceMask) {
      const trimmed = value.trim();
      return trimmed.length > 0 && !isVaultReference(trimmed) ? MASKED_SECRET_VALUE : value;
    }
    return redactUrlCredentials(value);
  }
  if (forceMask) {
    return MASKED_SECRET_VALUE;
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
