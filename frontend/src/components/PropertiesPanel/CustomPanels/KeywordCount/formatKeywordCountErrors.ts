/**
 * @file Localized error message formatters for `KeywordCountPanelBody`.
 */

import type { IntlShape } from 'react-intl';
import type { KeywordCandidateError, KeywordListError } from './keywordCountValidation';
import { messages } from './KeywordCount.messages';

export function formatKeywordCandidateError(
  intl: IntlShape,
  err: KeywordCandidateError
): string {
  switch (err.code) {
    case 'max_keywords':
      return intl.formatMessage(messages.keywordsCapacityReached, { max: err.max });
    case 'empty':
      return intl.formatMessage(messages.keywordEmptyError);
    case 'whitespace_padding':
      return intl.formatMessage(messages.keywordPaddingError);
    case 'keyword_too_long':
      return intl.formatMessage(messages.keywordTooLongError, { max: err.max });
    case 'combined_too_long':
      return intl.formatMessage(messages.keywordCombinedTooLongError, { max: err.max });
    case 'duplicate':
      return intl.formatMessage(messages.keywordDuplicateError, { value: err.value });
    case 'literal_collision':
      return intl.formatMessage(messages.keywordLiteralCollisionError, {
        value: err.value,
        existing: err.existing,
      });
  }
}

export function formatKeywordListError(intl: IntlShape, err: KeywordListError): string {
  switch (err.code) {
    case 'too_many_keywords':
      return intl.formatMessage(messages.listTooManyError, {
        count: err.count,
        max: err.max,
      });
    case 'invalid_entry':
      return intl.formatMessage(messages.listInvalidEntryError, { index: err.index + 1 });
    case 'whitespace_padding':
      return intl.formatMessage(messages.listPaddingError, { index: err.index + 1 });
    case 'keyword_too_long':
      return intl.formatMessage(messages.listEntryTooLongError, {
        index: err.index + 1,
        max: err.max,
      });
    case 'combined_too_long':
      return intl.formatMessage(messages.listCombinedTooLongError, {
        total: err.total,
        max: err.max,
      });
    case 'duplicate':
      return intl.formatMessage(messages.listDuplicateError, {
        first: err.firstIndex + 1,
        second: err.secondIndex + 1,
      });
    case 'literal_collision':
      return intl.formatMessage(messages.listLiteralCollisionError, {
        first: err.firstIndex + 1,
        second: err.secondIndex + 1,
      });
  }
}
