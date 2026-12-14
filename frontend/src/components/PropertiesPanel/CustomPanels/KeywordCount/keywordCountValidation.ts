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

/** Canonical comparison key for literal-mode collision checks. */
function literalComparisonKey(
  value: string,
  form: UnicodeNormalizationForm,
  caseSensitive: boolean
): string {
  const normalized = applyUnicodeNormalization(value, form);
  return caseSensitive ? normalized : normalized.toLowerCase();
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

  if (candidate.length === 0 || candidate.trim().length === 0) {
    return { code: 'empty' };
  }

  if (candidate !== candidate.trim()) {
    return { code: 'whitespace_padding' };
  }

  const normalizedCandidate = applyUnicodeNormalization(
    candidate,
    options.unicodeNormalization
  );

  if (
    countCodePoints(candidate) > MAX_KEYWORD_CODE_POINTS ||
    countCodePoints(normalizedCandidate) > MAX_KEYWORD_CODE_POINTS
  ) {
    return { code: 'keyword_too_long', max: MAX_KEYWORD_CODE_POINTS };
  }

  if (existingKeywords.includes(candidate)) {
    return { code: 'duplicate', value: candidate };
  }

  if (options.matchMode === 'literal') {
    const candidateKey = literalComparisonKey(
      candidate,
      options.unicodeNormalization,
      options.caseSensitive
    );
    const colliding = existingKeywords.find(
      (kw) =>
        typeof kw === 'string' &&
        literalComparisonKey(kw, options.unicodeNormalization, options.caseSensitive) ===
          candidateKey
    );
    if (colliding !== undefined) {
      return { code: 'literal_collision', value: candidate, existing: colliding };
    }
  }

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

  if (rawTotal > MAX_COMBINED_CODE_POINTS || normalizedTotal > MAX_COMBINED_CODE_POINTS) {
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
  const seenExact = new Map<string, number>();
  const seenLiteral = new Map<string, number>();

  for (let idx = 0; idx < keywords.length; idx += 1) {
    const kw: unknown = keywords[idx];
    if (typeof kw !== 'string' || kw.length === 0 || kw.trim().length === 0) {
      return { code: 'invalid_entry', index: idx };
    }
    if (kw !== kw.trim()) {
      return { code: 'whitespace_padding', index: idx };
    }

    const rawLen = countCodePoints(kw);
    const normalized = applyUnicodeNormalization(kw, options.unicodeNormalization);
    const normLen = countCodePoints(normalized);

    if (rawLen > MAX_KEYWORD_CODE_POINTS || normLen > MAX_KEYWORD_CODE_POINTS) {
      return { code: 'keyword_too_long', index: idx, max: MAX_KEYWORD_CODE_POINTS };
    }

    rawTotal += rawLen;
    normalizedTotal += normLen;

    const existingExactIdx = seenExact.get(kw);
    if (existingExactIdx !== undefined) {
      return { code: 'duplicate', firstIndex: existingExactIdx, secondIndex: idx };
    }
    seenExact.set(kw, idx);

    if (options.matchMode === 'literal') {
      const litKey = literalComparisonKey(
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

  if (rawTotal > MAX_COMBINED_CODE_POINTS) {
    return { code: 'combined_too_long', total: rawTotal, max: MAX_COMBINED_CODE_POINTS };
  }

  if (normalizedTotal > MAX_COMBINED_CODE_POINTS) {
    return { code: 'combined_too_long', total: normalizedTotal, max: MAX_COMBINED_CODE_POINTS };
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
  const modeError = validateModeConstraints(propertyValues);
  if (modeError !== null) {
    return true;
  }

  const matchMode = (propertyValues[ATTR.MATCH_MODE] ??
    KEYWORD_COUNT_DEFAULTS.MATCH_MODE) as MatchMode;
  const unicodeNormalization = (propertyValues[ATTR.UNICODE_NORMALIZATION] ??
    KEYWORD_COUNT_DEFAULTS.UNICODE_NORMALIZATION) as UnicodeNormalizationForm;
  const rawCaseSensitive = propertyValues[ATTR.CASE_SENSITIVE];
  const caseSensitive: boolean =
    typeof rawCaseSensitive === 'boolean'
      ? rawCaseSensitive
      : KEYWORD_COUNT_DEFAULTS.CASE_SENSITIVE;

  const keywords = propertyValues[ATTR.KEYWORDS];
  if (!Array.isArray(keywords) || keywords.length === 0) {
    return true;
  }

  if (
    validateKeywordList(keywords, {
      matchMode,
      caseSensitive,
      unicodeNormalization,
    }) !== null
  ) {
    return true;
  }

  if (validateLemmatizerModel(matchMode, propertyValues[ATTR.LEMMATIZER_MODEL]) !== null) {
    return true;
  }

  if (!isDocColumnValid(propertyValues[ATTR.DOC_COLUMN])) {
    return true;
  }

  return false;
}
