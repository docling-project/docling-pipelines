/**
 * @file Pure client-side validation helpers for the `keyword_count` operator.
 *
 * Shared between `KeywordCountPanelBody` (inline errors) and `saveValidation.ts`
 * (Save-button gating) so both always agree on configuration validity.
 */

import {
  KEYWORD_COUNT_ATTRIBUTE as ATTR,
  KEYWORD_COUNT_DEFAULTS,
  KEYWORD_COUNT_LIMITS,
  LEMMATIZER_MODEL_IDENTIFIER_REGEX,
  MATCH_MODES,
  SNOWBALL_LANGUAGES,
  UNICODE_NORMALIZATION_FORMS,
  type MatchMode,
  type SnowballLanguage,
  type UnicodeNormalizationForm,
} from './constants';

export interface KeywordValidationOptions {
  matchMode: MatchMode;
  caseSensitive: boolean;
  unicodeNormalization: UnicodeNormalizationForm;
}

export type KeywordCandidateError =
  | { code: 'max_keywords'; max: number }
  | { code: 'empty' }
  | { code: 'whitespace_padding' }
  | { code: 'keyword_too_long'; max: number }
  | { code: 'combined_too_long'; max: number }
  | { code: 'duplicate'; value: string }
  | { code: 'literal_collision'; value: string; existing: string };

export type KeywordListError =
  | { code: 'too_many_keywords'; count: number; max: number }
  | { code: 'invalid_entry'; index: number }
  | { code: 'whitespace_padding'; index: number }
  | { code: 'keyword_too_long'; index: number; max: number }
  | { code: 'combined_too_long'; total: number; max: number }
  | { code: 'duplicate'; firstIndex: number; secondIndex: number }
  | { code: 'literal_collision'; firstIndex: number; secondIndex: number };

export type LemmatizerModelError = 'required' | 'invalid_identifier' | null;

export type ModeConstraintError =
  | 'invalid_match_mode'
  | 'invalid_unicode_normalization'
  | 'invalid_language'
  | 'case_sensitive_not_allowed'
  | 'whole_word_required'
  | 'unexpected_lemmatizer_model'
  | null;

/**
 * Full Unicode casefold substitutions that differ from JS `toLowerCase()`.
 * Covers the most common multi-character and special folds (e.g. German ß/ẞ → ss,
 * Turkish İ → i̇, Greek final sigma ς → σ, micro sign µ → μ, Latin ligatures)
 * to match Python `str.casefold()` for literal-mode collision and length checks.
 */
const CASEFOLD_MAP: Record<string, string> = {
  '\u00DF': 'ss', // ß
  '\u1E9E': 'ss', // ẞ
  '\u0130': 'i\u0307', // İ
  '\u03C2': '\u03C3', // ς → σ
  '\u00B5': '\u03BC', // µ → μ
  '\u017F': 's', // ſ → s
  '\u0149': '\u02BCn', // ŉ
  '\u01F0': 'j\u030C', // ǰ
  '\uFB00': 'ff', // ﬀ
  '\uFB01': 'fi', // ﬁ
  '\uFB02': 'fl', // ﬂ
  '\uFB03': 'ffi', // ﬃ
  '\uFB04': 'ffl', // ﬄ
  '\uFB05': 'st', // ﬅ
  '\uFB06': 'st', // ﬆ
};

const CASEFOLD_REGEX = new RegExp(`[${Object.keys(CASEFOLD_MAP).join('')}]`, 'g');

/**
 * True when a single Unicode code point is stripped by Python's `str.strip()`:
 * Unicode `White_Space` (`\p{White_Space}`) plus ASCII/C1 bidirectional
 * separators (`0x1C`–`0x1F`, `0x85`). Unlike JS `String.prototype.trim()`,
 * BOM (`0xFEFF`) is not treated as whitespace by Python `str.strip()`.
 */
const UNICODE_WHITE_SPACE_CHAR_REGEX = /^\p{White_Space}$/u;

function isPythonWhitespaceChar(ch: string): boolean {
  const cp = ch.codePointAt(0);
  if (cp !== undefined && ((cp >= 0x1c && cp <= 0x1f) || cp === 0x85)) {
    return true;
  }
  return UNICODE_WHITE_SPACE_CHAR_REGEX.test(ch);
}

/** Counts Unicode code points rather than UTF-16 code units. */
export function countCodePoints(value: string): number {
  return [...value].length;
}

/** Applies the configured Unicode normalization form (`NFC`, `NFKC`, or `none`). */
export function applyUnicodeNormalization(
  value: string,
  form: UnicodeNormalizationForm
): string {
  if (form === 'none') {
    return value;
  }
  return value.normalize(form);
}

/** Approximates Python `str.casefold()` for client-side literal parity. */
export function caseFold(value: string): string {
  return value
    .replace(CASEFOLD_REGEX, (ch) => CASEFOLD_MAP[ch] ?? ch)
    .toLowerCase()
    .replace(CASEFOLD_REGEX, (ch) => CASEFOLD_MAP[ch] ?? ch);
}

/** True when `value` is empty or contains only Python `str.strip()` whitespace. */
export function isBlankPythonWhitespace(value: string): boolean {
  if (value.length === 0) {
    return true;
  }
  for (const ch of value) {
    if (!isPythonWhitespaceChar(ch)) {
      return false;
    }
  }
  return true;
}

/** True when `value` starts or ends with Python `str.strip()` whitespace. */
export function hasLeadingOrTrailingWhitespace(value: string): boolean {
  const chars = [...value];
  const first = chars[0];
  const last = chars[chars.length - 1];
  return (
    (first !== undefined && isPythonWhitespaceChar(first)) ||
    (last !== undefined && isPythonWhitespaceChar(last))
  );
}

/** Canonical comparison key for literal-mode collision and length checks. */
function canonicalLiteralKeyword(
  value: string,
  form: UnicodeNormalizationForm,
  caseSensitive: boolean
): string {
  const normalized = applyUnicodeNormalization(value, form);
  return caseSensitive ? normalized : caseFold(normalized);
}

/** Effective code-point length checked against backend pre- and post-canonical limits. */
function maxEffectiveCodePoints(
  value: string,
  options: KeywordValidationOptions
): number {
  const rawLen = countCodePoints(value);
  const normLen = countCodePoints(
    applyUnicodeNormalization(value, options.unicodeNormalization)
  );
  if (options.matchMode === 'literal') {
    const canonLen = countCodePoints(
      canonicalLiteralKeyword(value, options.unicodeNormalization, options.caseSensitive)
    );
    return Math.max(rawLen, normLen, canonLen);
  }
  return Math.max(rawLen, normLen);
}

export function isValidMatchMode(value: unknown): value is MatchMode {
  return typeof value === 'string' && (MATCH_MODES as readonly string[]).includes(value);
}

export function isValidUnicodeNormalization(value: unknown): value is UnicodeNormalizationForm {
  return (
    typeof value === 'string' &&
    (UNICODE_NORMALIZATION_FORMS as readonly string[]).includes(value)
  );
}

export function isValidSnowballLanguage(value: unknown): value is SnowballLanguage {
  return (
    typeof value === 'string' &&
    (SNOWBALL_LANGUAGES as readonly string[]).includes(value)
  );
}

/**
 * Validates a single candidate keyword before committing it to `existingKeywords`.
 * Returns a structured error descriptor or `null` when valid.
 */
export function validateKeywordCandidate(
  candidate: string,
  existingKeywords: string[],
  options: KeywordValidationOptions
): KeywordCandidateError | null {
  const { MAX_KEYWORDS, MAX_KEYWORD_CODE_POINTS, MAX_COMBINED_CODE_POINTS } =
    KEYWORD_COUNT_LIMITS;

  if (existingKeywords.length >= MAX_KEYWORDS) {
    return { code: 'max_keywords', max: MAX_KEYWORDS };
  }

  if (isBlankPythonWhitespace(candidate)) {
    return { code: 'empty' };
  }

  if (hasLeadingOrTrailingWhitespace(candidate)) {
    return { code: 'whitespace_padding' };
  }

  if (maxEffectiveCodePoints(candidate, options) > MAX_KEYWORD_CODE_POINTS) {
    return { code: 'keyword_too_long', max: MAX_KEYWORD_CODE_POINTS };
  }

  if (existingKeywords.includes(candidate)) {
    return { code: 'duplicate', value: candidate };
  }

  if (options.matchMode === 'literal') {
    const candidateKey = canonicalLiteralKeyword(
      candidate,
      options.unicodeNormalization,
      options.caseSensitive
    );
    const colliding = existingKeywords.find(
      (kw) =>
        typeof kw === 'string' &&
        canonicalLiteralKeyword(kw, options.unicodeNormalization, options.caseSensitive) ===
          candidateKey
    );
    if (colliding !== undefined) {
      return { code: 'literal_collision', value: candidate, existing: colliding };
    }
  }

  const normalizedCandidate = applyUnicodeNormalization(
    candidate,
    options.unicodeNormalization
  );

  const rawTotal =
    existingKeywords.reduce(
      (sum, kw) => sum + (typeof kw === 'string' ? countCodePoints(kw) : 0),
      0
    ) + countCodePoints(candidate);

  const normalizedTotal =
    existingKeywords.reduce(
      (sum, kw) =>
        sum +
        (typeof kw === 'string'
          ? countCodePoints(applyUnicodeNormalization(kw, options.unicodeNormalization))
          : 0),
      0
    ) + countCodePoints(normalizedCandidate);

  const canonicalTotal =
    options.matchMode === 'literal'
      ? existingKeywords.reduce(
          (sum, kw) =>
            sum +
            (typeof kw === 'string'
              ? countCodePoints(
                  canonicalLiteralKeyword(
                    kw,
                    options.unicodeNormalization,
                    options.caseSensitive
                  )
                )
              : 0),
          0
        ) +
        countCodePoints(
          canonicalLiteralKeyword(
            candidate,
            options.unicodeNormalization,
            options.caseSensitive
          )
        )
      : normalizedTotal;

  if (
    rawTotal > MAX_COMBINED_CODE_POINTS ||
    normalizedTotal > MAX_COMBINED_CODE_POINTS ||
    canonicalTotal > MAX_COMBINED_CODE_POINTS
  ) {
    return { code: 'combined_too_long', max: MAX_COMBINED_CODE_POINTS };
  }

  return null;
}

/**
 * Validates an entire committed keyword list (for pre-existing JSON configs,
 * normalization form changes, or case-sensitivity toggles).
 *
 * Returns `null` for an empty list so empty-state UI is not conflated with
 * malformed-entry errors; Save gating handles empty lists separately.
 */
export function validateKeywordList(
  keywords: unknown,
  options: KeywordValidationOptions
): KeywordListError | null {
  if (!Array.isArray(keywords) || keywords.length === 0) {
    return null;
  }

  const { MAX_KEYWORDS, MAX_KEYWORD_CODE_POINTS, MAX_COMBINED_CODE_POINTS } =
    KEYWORD_COUNT_LIMITS;

  if (keywords.length > MAX_KEYWORDS) {
    return { code: 'too_many_keywords', count: keywords.length, max: MAX_KEYWORDS };
  }

  let rawTotal = 0;
  let normalizedTotal = 0;
  let canonicalTotal = 0;
  const seenExact = new Map<string, number>();
  const seenLiteral = new Map<string, number>();

  for (let idx = 0; idx < keywords.length; idx += 1) {
    const kw: unknown = keywords[idx];
    if (typeof kw !== 'string' || isBlankPythonWhitespace(kw)) {
      return { code: 'invalid_entry', index: idx };
    }
    if (hasLeadingOrTrailingWhitespace(kw)) {
      return { code: 'whitespace_padding', index: idx };
    }

    const rawLen = countCodePoints(kw);
    const normalized = applyUnicodeNormalization(kw, options.unicodeNormalization);
    const normLen = countCodePoints(normalized);
    const canonLen =
      options.matchMode === 'literal'
        ? countCodePoints(
            canonicalLiteralKeyword(kw, options.unicodeNormalization, options.caseSensitive)
          )
        : normLen;

    if (
      rawLen > MAX_KEYWORD_CODE_POINTS ||
      normLen > MAX_KEYWORD_CODE_POINTS ||
      canonLen > MAX_KEYWORD_CODE_POINTS
    ) {
      return { code: 'keyword_too_long', index: idx, max: MAX_KEYWORD_CODE_POINTS };
    }

    rawTotal += rawLen;
    normalizedTotal += normLen;
    canonicalTotal += canonLen;

    const existingExactIdx = seenExact.get(kw);
    if (existingExactIdx !== undefined) {
      return { code: 'duplicate', firstIndex: existingExactIdx, secondIndex: idx };
    }
    seenExact.set(kw, idx);

    if (options.matchMode === 'literal') {
      const litKey = canonicalLiteralKeyword(
        kw,
        options.unicodeNormalization,
        options.caseSensitive
      );
      const existingLitIdx = seenLiteral.get(litKey);
      if (existingLitIdx !== undefined) {
        return { code: 'literal_collision', firstIndex: existingLitIdx, secondIndex: idx };
      }
      seenLiteral.set(litKey, idx);
    }
  }

  const maxTotal = Math.max(rawTotal, normalizedTotal, canonicalTotal);
  if (maxTotal > MAX_COMBINED_CODE_POINTS) {
    return { code: 'combined_too_long', total: maxTotal, max: MAX_COMBINED_CODE_POINTS };
  }

  return null;
}

/** Validates `lemmatizer_model` when `matchMode === 'lemma'`. */
export function validateLemmatizerModel(
  matchMode: MatchMode,
  value: unknown
): LemmatizerModelError {
  if (matchMode !== 'lemma') {
    return null;
  }
  if (typeof value !== 'string' || value.trim().length === 0) {
    return 'required';
  }
  if (!LEMMATIZER_MODEL_IDENTIFIER_REGEX.test(value)) {
    return 'invalid_identifier';
  }
  return null;
}

/**
 * Validates `doc_column`. Omitted (`undefined`) is valid because the backend
 * defaults to `'content'`, whereas an explicit blank/whitespace string is invalid.
 */
export function isDocColumnValid(value: unknown): boolean {
  if (value === undefined) {
    return true;
  }
  return typeof value === 'string' && value.trim().length > 0;
}

/** Validates cross-field mode constraints against backend rules. */
export function validateModeConstraints(
  propertyValues: Record<string, unknown>
): ModeConstraintError {
  const rawMode = propertyValues[ATTR.MATCH_MODE] ?? KEYWORD_COUNT_DEFAULTS.MATCH_MODE;
  if (!isValidMatchMode(rawMode)) {
    return 'invalid_match_mode';
  }

  const rawNorm =
    propertyValues[ATTR.UNICODE_NORMALIZATION] ?? KEYWORD_COUNT_DEFAULTS.UNICODE_NORMALIZATION;
  if (!isValidUnicodeNormalization(rawNorm)) {
    return 'invalid_unicode_normalization';
  }

  const caseSensitive =
    propertyValues[ATTR.CASE_SENSITIVE] ?? KEYWORD_COUNT_DEFAULTS.CASE_SENSITIVE;
  const wholeWord = propertyValues[ATTR.WHOLE_WORD] ?? KEYWORD_COUNT_DEFAULTS.WHOLE_WORD;
  const lemmatizerModel = propertyValues[ATTR.LEMMATIZER_MODEL];
  const language = propertyValues[ATTR.LANGUAGE] ?? KEYWORD_COUNT_DEFAULTS.LANGUAGE;

  const isLinguistic = rawMode === 'stem' || rawMode === 'lemma';

  if (isLinguistic && caseSensitive !== false) {
    return 'case_sensitive_not_allowed';
  }

  if (isLinguistic && wholeWord !== true) {
    return 'whole_word_required';
  }

  if (rawMode !== 'lemma' && lemmatizerModel !== undefined && lemmatizerModel !== null) {
    return 'unexpected_lemmatizer_model';
  }

  if (rawMode === 'stem' && !isValidSnowballLanguage(language)) {
    return 'invalid_language';
  }

  return null;
}

/**
 * Top-level validator registered in `saveValidation.ts` (`OPERATOR_VALUE_VALIDATORS`).
 * Returns `true` when Save must be disabled.
 */
export function hasInvalidKeywordCountConfig(
  propertyValues: Record<string, unknown>
): boolean {
  if (validateModeConstraints(propertyValues) !== null) {
    return true;
  }

  const rawMode = propertyValues[ATTR.MATCH_MODE] ?? KEYWORD_COUNT_DEFAULTS.MATCH_MODE;
  const rawNorm =
    propertyValues[ATTR.UNICODE_NORMALIZATION] ?? KEYWORD_COUNT_DEFAULTS.UNICODE_NORMALIZATION;

  if (!isValidMatchMode(rawMode) || !isValidUnicodeNormalization(rawNorm)) {
    return true;
  }

  const rawCaseSensitive = propertyValues[ATTR.CASE_SENSITIVE];
  const caseSensitive: boolean =
    typeof rawCaseSensitive === 'boolean'
      ? rawCaseSensitive
      : KEYWORD_COUNT_DEFAULTS.CASE_SENSITIVE;

  const keywords = propertyValues[ATTR.KEYWORDS];
  if (!Array.isArray(keywords) || keywords.length < KEYWORD_COUNT_LIMITS.MIN_KEYWORDS) {
    return true;
  }

  if (
    validateKeywordList(keywords, {
      matchMode: rawMode,
      caseSensitive,
      unicodeNormalization: rawNorm,
    }) !== null
  ) {
    return true;
  }

  if (validateLemmatizerModel(rawMode, propertyValues[ATTR.LEMMATIZER_MODEL]) !== null) {
    return true;
  }

  if (!isDocColumnValid(propertyValues[ATTR.DOC_COLUMN])) {
    return true;
  }

  return false;
}
