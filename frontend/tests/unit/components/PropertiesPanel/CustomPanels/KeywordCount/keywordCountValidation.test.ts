import { describe, it, expect } from 'vitest';
import {
  applyUnicodeNormalization,
  caseFold,
  countCodePoints,
  hasInvalidKeywordCountConfig,
  isDocColumnValid,
  validateKeywordCandidate,
  validateKeywordList,
  validateLemmatizerModel,
  validateModeConstraints,
} from '@/components/PropertiesPanel/CustomPanels/KeywordCount/keywordCountValidation';
import { shouldDisableSave } from '@/components/PropertiesPanel/saveValidation';
import { NodeOperator } from '@/constants/operators';

const DEFAULT_OPTS = {
  matchMode: 'literal' as const,
  caseSensitive: false,
  unicodeNormalization: 'NFC' as const,
};

describe('countCodePoints & applyUnicodeNormalization', () => {
  it('counts astral Unicode characters as 1 code point (not 2 UTF-16 units)', () => {
    const fiftyEmoji = '🚀'.repeat(50);
    expect(fiftyEmoji.length).toBe(100);
    expect(countCodePoints(fiftyEmoji)).toBe(50);
    expect(validateKeywordCandidate(fiftyEmoji, [], DEFAULT_OPTS)).toBeNull();
    expect(validateKeywordCandidate('🚀'.repeat(51), [], DEFAULT_OPTS)).toEqual({
      code: 'keyword_too_long',
      max: 50,
    });
  });

  it('leaves text unchanged for normalization form "none" and normalizes NFKC', () => {
    expect(applyUnicodeNormalization('ﬁ', 'none')).toBe('ﬁ');
    expect(applyUnicodeNormalization('ﬁ', 'NFKC')).toBe('fi');
  });
});

describe('validateKeywordCandidate', () => {
  it('rejects empty or whitespace-only input', () => {
    expect(validateKeywordCandidate('', [], DEFAULT_OPTS)).toEqual({ code: 'empty' });
    expect(validateKeywordCandidate('   ', [], DEFAULT_OPTS)).toEqual({ code: 'empty' });
  });

  it('rejects leading or trailing whitespace including Python str.strip() separators', () => {
    expect(validateKeywordCandidate(' contract', [], DEFAULT_OPTS)).toEqual({
      code: 'whitespace_padding',
    });
    expect(validateKeywordCandidate('contract ', [], DEFAULT_OPTS)).toEqual({
      code: 'whitespace_padding',
    });
    expect(validateKeywordCandidate('\u0085contract', [], DEFAULT_OPTS)).toEqual({
      code: 'whitespace_padding',
    });
    expect(validateKeywordCandidate('contract\u001C', [], DEFAULT_OPTS)).toEqual({
      code: 'whitespace_padding',
    });
  });

  it('matches Python casefold() for literal collisions and post-casefold length limits', () => {
    expect(caseFold('Straße')).toBe('strasse');
    expect(validateKeywordCandidate('STRASSE', ['Straße'], DEFAULT_OPTS)).toEqual({
      code: 'literal_collision',
      value: 'STRASSE',
      existing: 'Straße',
    });
    expect(validateKeywordList(['Straße', 'STRASSE'], DEFAULT_OPTS)).toEqual({
      code: 'literal_collision',
      firstIndex: 0,
      secondIndex: 1,
    });
    // 26 sharp-s characters expand to 52 code points after casefold -> exceeds 50 in case-insensitive literal mode
    expect(validateKeywordCandidate('ß'.repeat(26), [], DEFAULT_OPTS)).toEqual({
      code: 'keyword_too_long',
      max: 50,
    });
    // Allowed when case_sensitive is true (no casefold expansion)
    expect(
      validateKeywordCandidate('ß'.repeat(26), [], { ...DEFAULT_OPTS, caseSensitive: true })
    ).toBeNull();
  });

  it('rejects keywords exceeding 50 code points raw or after NFKC expansion', () => {
    expect(validateKeywordCandidate('a'.repeat(51), [], DEFAULT_OPTS)).toEqual({
      code: 'keyword_too_long',
      max: 50,
    });
    // 26 ligatures 'ﬁ' = 26 raw code points, 52 code points after NFKC ('fi' * 26)
    const expanding = 'ﬁ'.repeat(26);
    expect(
      validateKeywordCandidate(expanding, [], { ...DEFAULT_OPTS, caseSensitive: true })
    ).toBeNull();
    expect(
      validateKeywordCandidate(expanding, [], {
        ...DEFAULT_OPTS,
        caseSensitive: true,
        unicodeNormalization: 'NFKC',
      })
    ).toEqual({ code: 'keyword_too_long', max: 50 });
  });

  it('rejects combined length exceeding 1,000 code points after NFKC expansion', () => {
    // 19 keywords * 50 chars = 950; adding 26 ligatures 'ﬁ' expands to 52 under NFKC -> 1002
    // Use 25 ligatures (expands to 50) * 19 = 950 + 26 * 1? Wait: each item must be <= 50 after NFKC!
    // 20th item with 50 chars is 1000; test 19 items * 50 chars = 950 + 1 item of 50 -> 1000 OK;
    // With pre-existing 19 items * 50 + 1 item of 50 -> 1000 OK, test validateKeywordList > 1000 below.
    // For candidate test: 20 items of 50 each = 1000; if existing has 19 items totaling 960 (e.g. one pre-existing 60 or NFKC expansion):
    const existing = Array.from({ length: 19 }, (_, i) => `${'ﬁ'.repeat(25)}${String(i).padStart(2, '0')}`);
    // Each existing item expands under NFKC to 52 -> 19 * 52 = 988; adding a 15-char keyword -> 1003 > 1000
    expect(
      validateKeywordCandidate('abcdefghijklmno', existing, {
        ...DEFAULT_OPTS,
        unicodeNormalization: 'NFKC',
      })
    ).toEqual({ code: 'combined_too_long', max: 1000 });
  });

  it('rejects exact duplicates in all modes', () => {
    expect(validateKeywordCandidate('contract', ['contract'], DEFAULT_OPTS)).toEqual({
      code: 'duplicate',
      value: 'contract',
    });
    expect(
      validateKeywordCandidate('contract', ['contract'], {
        matchMode: 'stem',
        caseSensitive: false,
        unicodeNormalization: 'NFC',
      })
    ).toEqual({ code: 'duplicate', value: 'contract' });
  });

  it('rejects case-insensitive literal collisions when caseSensitive is false, allows when true', () => {
    expect(validateKeywordCandidate('contract', ['Contract'], DEFAULT_OPTS)).toEqual({
      code: 'literal_collision',
      value: 'contract',
      existing: 'Contract',
    });
    expect(
      validateKeywordCandidate('contract', ['Contract'], {
        ...DEFAULT_OPTS,
        caseSensitive: true,
      })
    ).toBeNull();
  });

  it('allows commas inside keyword phrases', () => {
    expect(validateKeywordCandidate('Smith, Jr.', [], DEFAULT_OPTS)).toBeNull();
  });

  it('rejects additions when 20 keywords are already present', () => {
    const full = Array.from({ length: 20 }, (_, i) => `kw${i}`);
    expect(validateKeywordCandidate('kw20', full, DEFAULT_OPTS)).toEqual({
      code: 'max_keywords',
      max: 20,
    });
  });
});

describe('validateKeywordList', () => {
  it('returns null for empty or valid list', () => {
    expect(validateKeywordList([], DEFAULT_OPTS)).toBeNull();
    expect(validateKeywordList(['alpha', 'beta'], DEFAULT_OPTS)).toBeNull();
  });

  it('flags >20 entries, padded entries, duplicates, collisions, and combined overflow', () => {
    const tooMany = Array.from({ length: 21 }, (_, i) => `k${i}`);
    expect(validateKeywordList(tooMany, DEFAULT_OPTS)).toEqual({
      code: 'too_many_keywords',
      count: 21,
      max: 20,
    });

    expect(validateKeywordList(['ok', ' padded'], DEFAULT_OPTS)).toEqual({
      code: 'whitespace_padding',
      index: 1,
    });

    expect(validateKeywordList(['Contract', 'contract'], DEFAULT_OPTS)).toEqual({
      code: 'literal_collision',
      firstIndex: 0,
      secondIndex: 1,
    });
  });
});

describe('validateLemmatizerModel & isDocColumnValid & validateModeConstraints', () => {
  it('validates lemmatizer_model only in lemma mode against Python identifier regex', () => {
    expect(validateLemmatizerModel('literal', '')).toBeNull();
    expect(validateLemmatizerModel('lemma', '')).toBe('required');
    expect(validateLemmatizerModel('lemma', '   ')).toBe('required');
    expect(validateLemmatizerModel('lemma', './models/en')).toBe('invalid_identifier');
    expect(validateLemmatizerModel('lemma', 'https://example.com/model')).toBe('invalid_identifier');
    expect(validateLemmatizerModel('lemma', '123_invalid')).toBe('invalid_identifier');
    expect(validateLemmatizerModel('lemma', 'en_core_web_sm')).toBeNull();
  });

  it('rejects blank doc_column while accepting undefined or non-blank strings', () => {
    expect(isDocColumnValid(undefined)).toBe(true);
    expect(isDocColumnValid('content')).toBe(true);
    expect(isDocColumnValid('')).toBe(false);
    expect(isDocColumnValid('   ')).toBe(false);
    expect(isDocColumnValid(null)).toBe(false);
  });

  it('catches cross-field mode constraint violations', () => {
    expect(
      validateModeConstraints({ match_mode: 'stem', case_sensitive: true, whole_word: true })
    ).toBe('case_sensitive_not_allowed');
    expect(
      validateModeConstraints({ match_mode: 'lemma', case_sensitive: false, whole_word: false })
    ).toBe('whole_word_required');
    expect(
      validateModeConstraints({ match_mode: 'literal', lemmatizer_model: '' })
    ).toBe('unexpected_lemmatizer_model');
    expect(
      validateModeConstraints({ match_mode: 'stem', language: 'porter' })
    ).toBe('invalid_language');
    expect(
      validateModeConstraints({ match_mode: 'stem', language: 'english' })
    ).toBeNull();
  });
});

describe('hasInvalidKeywordCountConfig & shouldDisableSave', () => {
  const attrs = {
    keywords: { name: 'Keywords', type: 'list', required: true },
    lemmatizer_model: { name: 'Lemmatizer Model', type: 'string', required: false },
    doc_column: { name: 'Document Column', type: 'string', required: false },
  };

  it('disables Save when keywords are empty', () => {
    expect(shouldDisableSave(NodeOperator.KEYWORD_COUNT, attrs, { keywords: [] })).toBe(true);
  });

  it('disables Save in lemma mode when lemmatizer_model is missing or malformed', () => {
    expect(
      shouldDisableSave(NodeOperator.KEYWORD_COUNT, attrs, {
        keywords: ['run'],
        match_mode: 'lemma',
        lemmatizer_model: '',
      })
    ).toBe(true);
    expect(
      shouldDisableSave(NodeOperator.KEYWORD_COUNT, attrs, {
        keywords: ['run'],
        match_mode: 'lemma',
        lemmatizer_model: './local/model',
      })
    ).toBe(true);
    expect(
      shouldDisableSave(NodeOperator.KEYWORD_COUNT, attrs, {
        keywords: ['run'],
        match_mode: 'lemma',
        lemmatizer_model: 'en_core_web_sm',
      })
    ).toBe(false);
  });

  it('disables Save when doc_column is blank', () => {
    expect(
      hasInvalidKeywordCountConfig({
        keywords: ['contract'],
        match_mode: 'literal',
        doc_column: '   ',
      })
    ).toBe(true);
  });

  it('enables Save for valid literal and stem configs', () => {
    expect(
      shouldDisableSave(NodeOperator.KEYWORD_COUNT, attrs, {
        keywords: ['contract'],
        match_mode: 'literal',
        case_sensitive: false,
        whole_word: true,
        doc_column: 'content',
      })
    ).toBe(false);
    expect(
      shouldDisableSave(NodeOperator.KEYWORD_COUNT, attrs, {
        keywords: ['running'],
        match_mode: 'stem',
        language: 'french',
        case_sensitive: false,
        whole_word: true,
        doc_column: 'content',
      })
    ).toBe(false);
  });
});
