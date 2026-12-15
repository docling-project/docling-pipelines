import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  keywords: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywords',
    defaultMessage: 'Keywords',
  },
  keywordsDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordsDescription',
    defaultMessage:
      'Target keywords or phrases to count in each document (1–20 entries, up to 50 Unicode code points each, 1,000 total).',
  },
  keywordsPlaceholder: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordsPlaceholder',
    defaultMessage: 'Enter a keyword or phrase and press Enter',
  },
  keywordsHelperText: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordsHelperText',
    defaultMessage: '{count} of {max} keywords added.',
  },
  keywordsCapacityReached: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordsCapacityReached',
    defaultMessage: 'Maximum of {max} keywords reached. Remove a keyword to add another.',
  },
  keywordsTableTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordsTableTitle',
    defaultMessage: 'Configured keywords',
  },
  keywordEmptyError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordEmptyError',
    defaultMessage: 'Keyword cannot be empty or whitespace-only.',
  },
  keywordPaddingError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordPaddingError',
    defaultMessage: 'Remove leading or trailing whitespace before adding this keyword.',
  },
  keywordTooLongError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordTooLongError',
    defaultMessage: 'Each keyword must be at most {max} Unicode code points.',
  },
  keywordCombinedTooLongError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordCombinedTooLongError',
    defaultMessage: 'Combined keyword length cannot exceed {max} Unicode code points.',
  },
  keywordDuplicateError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordDuplicateError',
    defaultMessage: '"{value}" has already been added.',
  },
  keywordLiteralCollisionError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.keywordLiteralCollisionError',
    defaultMessage: '"{value}" matches existing keyword "{existing}" under current literal normalization settings.',
  },
  listErrorTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listErrorTitle',
    defaultMessage: 'Invalid keyword list',
  },
  listTooManyError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listTooManyError',
    defaultMessage: 'At most {max} keywords are allowed ({count} configured). Remove extra entries.',
  },
  listInvalidEntryError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listInvalidEntryError',
    defaultMessage: 'Keyword #{index} is empty or invalid. Remove it to continue.',
  },
  listPaddingError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listPaddingError',
    defaultMessage: 'Keyword #{index} has leading or trailing whitespace. Remove and re-add it without padding.',
  },
  listEntryTooLongError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listEntryTooLongError',
    defaultMessage: 'Keyword #{index} exceeds the {max}-code-point limit under the selected normalization.',
  },
  listCombinedTooLongError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listCombinedTooLongError',
    defaultMessage: 'Combined keyword length ({total}) exceeds the {max}-code-point limit under the selected normalization.',
  },
  listDuplicateError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listDuplicateError',
    defaultMessage: 'Keywords #{first} and #{second} are duplicates. Remove one to continue.',
  },
  listLiteralCollisionError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.listLiteralCollisionError',
    defaultMessage: 'Keywords #{first} and #{second} collide under current literal case/normalization settings.',
  },
  modeConstraintErrorTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.modeConstraintErrorTitle',
    defaultMessage: 'Incompatible mode settings',
  },
  modeConstraintErrorSubtitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.modeConstraintErrorSubtitle',
    defaultMessage: 'Re-select Match mode to reset incompatible saved parameters for the active mode.',
  },
  matchMode: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.matchMode',
    defaultMessage: 'Match mode',
  },
  matchModeDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.matchModeDescription',
    defaultMessage:
      'Matching strategy: literal (RE2 exact text), stem (Snowball stemmer), or lemma (spaCy lemmatizer).',
  },
  selectMatchMode: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.selectMatchMode',
    defaultMessage: 'Select match mode',
  },
  matchModeLiteral: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.matchModeLiteral',
    defaultMessage: 'Literal',
  },
  matchModeStem: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.matchModeStem',
    defaultMessage: 'Stem (Snowball)',
  },
  matchModeLemma: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.matchModeLemma',
    defaultMessage: 'Lemma (spaCy)',
  },
  caseSensitive: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.caseSensitive',
    defaultMessage: 'Case sensitive',
  },
  caseSensitiveDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.caseSensitiveDescription',
    defaultMessage: 'When enabled, matching respects letter case (literal mode only).',
  },
  wholeWord: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.wholeWord',
    defaultMessage: 'Whole word',
  },
  wholeWordDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.wholeWordDescription',
    defaultMessage: 'When enabled, only count matches on Unicode word boundaries (literal mode only).',
  },
  off: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.off',
    defaultMessage: 'Off',
  },
  on: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.on',
    defaultMessage: 'On',
  },
  language: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.language',
    defaultMessage: 'Stem language',
  },
  languageDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.languageDescription',
    defaultMessage: 'Snowball stemmer language used to normalize tokens in stem mode.',
  },
  selectLanguage: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.selectLanguage',
    defaultMessage: 'Select stem language',
  },
  langArabic: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langArabic',
    defaultMessage: 'Arabic',
  },
  langDanish: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langDanish',
    defaultMessage: 'Danish',
  },
  langDutch: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langDutch',
    defaultMessage: 'Dutch',
  },
  langEnglish: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langEnglish',
    defaultMessage: 'English',
  },
  langFinnish: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langFinnish',
    defaultMessage: 'Finnish',
  },
  langFrench: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langFrench',
    defaultMessage: 'French',
  },
  langGerman: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langGerman',
    defaultMessage: 'German',
  },
  langHungarian: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langHungarian',
    defaultMessage: 'Hungarian',
  },
  langItalian: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langItalian',
    defaultMessage: 'Italian',
  },
  langNorwegian: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langNorwegian',
    defaultMessage: 'Norwegian',
  },
  langPortuguese: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langPortuguese',
    defaultMessage: 'Portuguese',
  },
  langRomanian: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langRomanian',
    defaultMessage: 'Romanian',
  },
  langRussian: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langRussian',
    defaultMessage: 'Russian',
  },
  langSpanish: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langSpanish',
    defaultMessage: 'Spanish',
  },
  langSwedish: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.langSwedish',
    defaultMessage: 'Swedish',
  },
  lemmatizerModel: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmatizerModel',
    defaultMessage: 'Lemmatizer model',
  },
  lemmatizerModelRequiredLabel: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmatizerModelRequiredLabel',
    defaultMessage: 'Lemmatizer model (required)',
  },
  lemmatizerModelDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmatizerModelDescription',
    defaultMessage:
      'Installed spaCy model package name (plain Python identifier, e.g. en_core_web_sm). Paths and URLs are not permitted.',
  },
  lemmatizerModelPlaceholder: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmatizerModelPlaceholder',
    defaultMessage: 'e.g. en_core_web_sm',
  },
  lemmatizerModelRequiredError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmatizerModelRequiredError',
    defaultMessage: 'Lemmatizer model package name is required in lemma mode.',
  },
  lemmatizerModelInvalidError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmatizerModelInvalidError',
    defaultMessage: 'Model name must be a plain Python identifier (letters, digits, and underscores only; no paths or URLs).',
  },
  lemmaNoteTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmaNoteTitle',
    defaultMessage: 'Pre-installed spaCy model required',
  },
  lemmaNoteSubtitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.lemmaNoteSubtitle',
    defaultMessage:
      'Models must be installed in the backend environment and are never downloaded automatically. Each concurrent micro-batch loads its own pipeline instance; lower batch concurrency if memory is constrained.',
  },
  advancedConfig: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.advancedConfig',
    defaultMessage: 'Advanced configuration',
  },
  unicodeNormalization: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.unicodeNormalization',
    defaultMessage: 'Unicode normalization',
  },
  unicodeNormalizationDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.unicodeNormalizationDescription',
    defaultMessage: 'Unicode normalization form applied to both keywords and document text before matching.',
  },
  selectUnicodeNormalization: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.selectUnicodeNormalization',
    defaultMessage: 'Select normalization form',
  },
  unicodeNfc: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.unicodeNfc',
    defaultMessage: 'NFC (Canonical composition)',
  },
  unicodeNfkc: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.unicodeNfkc',
    defaultMessage: 'NFKC (Compatibility composition)',
  },
  unicodeNone: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.unicodeNone',
    defaultMessage: 'None',
  },
  allowOverlapping: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.allowOverlapping',
    defaultMessage: 'Allow overlapping matches',
  },
  allowOverlappingDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.allowOverlappingDescription',
    defaultMessage:
      'When enabled, overlapping occurrences are counted. When disabled, matching resumes after each matched span.',
  },
  docColumn: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.docColumn',
    defaultMessage: 'Document content column',
  },
  docColumnDescription: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.docColumnDescription',
    defaultMessage: 'Name of the upstream string column containing document text (default: content).',
  },
  docColumnRequiredError: {
    id: 'src.components.PropertiesPanel.CustomPanels.KeywordCount.docColumnRequiredError',
    defaultMessage: 'Document content column cannot be blank.',
  },
});
