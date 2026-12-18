import { describe, it, expect } from 'vitest';
import { createIntl, createIntlCache } from 'react-intl';
import {
  formatKeywordCandidateError,
  formatKeywordListError,
} from '@/components/PropertiesPanel/CustomPanels/KeywordCount/formatKeywordCountErrors';
import enMessages from '@/i18n/messages_en.json';

const intl = createIntl(
  { locale: 'en', messages: enMessages },
  createIntlCache()
);

describe('formatKeywordCandidateError', () => {
  it('formats all candidate error codes with interpolated values', () => {
    expect(
      formatKeywordCandidateError(intl, { code: 'max_keywords', max: 20 })
    ).toBe('Maximum of 20 keywords reached. Remove a keyword to add another.');

    expect(formatKeywordCandidateError(intl, { code: 'empty' })).toBe(
      'Keyword cannot be empty or whitespace-only.'
    );

    expect(
      formatKeywordCandidateError(intl, { code: 'whitespace_padding' })
    ).toBe('Remove leading or trailing whitespace before adding this keyword.');

    expect(
      formatKeywordCandidateError(intl, { code: 'keyword_too_long', max: 50 })
    ).toBe('Each keyword must be at most 50 Unicode code points.');

    expect(
      formatKeywordCandidateError(intl, { code: 'combined_too_long', max: 1000 })
    ).toBe('Combined keyword length cannot exceed 1000 Unicode code points.');

    expect(
      formatKeywordCandidateError(intl, { code: 'duplicate', value: 'contract' })
    ).toBe('"contract" has already been added.');

    expect(
      formatKeywordCandidateError(intl, {
        code: 'literal_collision',
        value: 'contract',
        existing: 'Contract',
      })
    ).toBe(
      '"contract" matches existing keyword "Contract" under current literal normalization settings.'
    );
  });
});

describe('formatKeywordListError', () => {
  it('formats all list error codes with 1-based indices and interpolated limits', () => {
    expect(
      formatKeywordListError(intl, { code: 'too_many_keywords', count: 22, max: 20 })
    ).toBe('At most 20 keywords are allowed (22 configured). Remove extra entries.');

    expect(
      formatKeywordListError(intl, { code: 'invalid_entry', index: 0 })
    ).toBe('Keyword #1 is empty or invalid. Remove it to continue.');

    expect(
      formatKeywordListError(intl, { code: 'whitespace_padding', index: 2 })
    ).toBe(
      'Keyword #3 has leading or trailing whitespace. Remove and re-add it without padding.'
    );

    expect(
      formatKeywordListError(intl, { code: 'keyword_too_long', index: 1, max: 50 })
    ).toBe(
      'Keyword #2 exceeds the 50-code-point limit under the selected normalization.'
    );

    expect(
      formatKeywordListError(intl, {
        code: 'combined_too_long',
        total: 1010,
        max: 1000,
      })
    ).toBe(
      'Combined keyword length (1010) exceeds the 1000-code-point limit under the selected normalization.'
    );

    expect(
      formatKeywordListError(intl, {
        code: 'duplicate',
        firstIndex: 0,
        secondIndex: 3,
      })
    ).toBe('Keywords #1 and #4 are duplicates. Remove one to continue.');

    expect(
      formatKeywordListError(intl, {
        code: 'literal_collision',
        firstIndex: 1,
        secondIndex: 4,
      })
    ).toBe(
      'Keywords #2 and #5 collide under current literal case/normalization settings.'
    );
  });
});
