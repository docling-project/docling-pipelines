/**
 * Attribute keys, valid option sets, boundary limits, and defaults for the
 * `keyword_count` operator.
 *
 * Keys and limits mirror `KeywordCountOperator` in
 * `src/docpipe/core/operators/functional/keyword_count.py`.
 */

export const KEYWORD_COUNT_ATTRIBUTE = {
  /** Required list of 1–20 keywords or phrases to count */
  KEYWORDS: 'keywords',
  /** Matching strategy: 'literal' | 'stem' | 'lemma' */
  MATCH_MODE: 'match_mode',
  /** Literal-mode case sensitivity flag (must be false for stem/lemma) */
  CASE_SENSITIVE: 'case_sensitive',
  /** Literal-mode word boundary flag (must be true for stem/lemma) */
  WHOLE_WORD: 'whole_word',
  /** Stem-mode Snowball language */
  LANGUAGE: 'language',
  /** Lemma-mode installed spaCy package name */
  LEMMATIZER_MODEL: 'lemmatizer_model',
  /** Unicode normalization form: 'NFC' | 'NFKC' | 'none' */
  UNICODE_NORMALIZATION: 'unicode_normalization',
  /** Whether overlapping matches are counted */
  ALLOW_OVERLAPPING: 'allow_overlapping',
  /** Input text column name */
  DOC_COLUMN: 'doc_column',
} as const;

export const MATCH_MODES = ['literal', 'stem', 'lemma'] as const;
export type MatchMode = (typeof MATCH_MODES)[number];

export const UNICODE_NORMALIZATION_FORMS = ['NFC', 'NFKC', 'none'] as const;
export type UnicodeNormalizationForm = (typeof UNICODE_NORMALIZATION_FORMS)[number];

/**
 * The 15 Snowball stemmer languages supported by `KeywordCountOperator`.
 * Backend metadata currently lists these only in description text, so the UI
 * maintains the authoritative fallback list here.
 */
export const SNOWBALL_LANGUAGES = [
  'arabic',
  'danish',
  'dutch',
  'english',
  'finnish',
  'french',
  'german',
  'hungarian',
  'italian',
  'norwegian',
  'portuguese',
  'romanian',
  'russian',
  'spanish',
  'swedish',
] as const;
export type SnowballLanguage = (typeof SNOWBALL_LANGUAGES)[number];

export const KEYWORD_COUNT_LIMITS = {
  MIN_KEYWORDS: 1,
  MAX_KEYWORDS: 20,
  MAX_KEYWORD_CODE_POINTS: 50,
  MAX_COMBINED_CODE_POINTS: 1000,
} as const;

/** Plain Python identifier regex matching backend `_is_valid_model_identifier`. */
export const LEMMATIZER_MODEL_IDENTIFIER_REGEX = /^[A-Za-z_][A-Za-z0-9_]*$/;

export const KEYWORD_COUNT_DEFAULTS = {
  MATCH_MODE: 'literal' as MatchMode,
  CASE_SENSITIVE: false,
  WHOLE_WORD: true,
  LANGUAGE: 'english' as SnowballLanguage,
  UNICODE_NORMALIZATION: 'NFC' as UnicodeNormalizationForm,
  ALLOW_OVERLAPPING: false,
  DOC_COLUMN: 'content',
} as const;
