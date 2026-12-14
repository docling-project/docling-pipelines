/**
 * @file Keyword Count operator properties panel body.
 *
 * Renders the configuration UI for the `keyword_count` operator node:
 * - Bounded `ListInput` for target keywords (1–20 entries, max 50 code points each,
 *   max 1,000 combined code points before/after normalization, no padding, comma-safe)
 * - Match mode selector (`literal`, `stem`, `lemma`) with conditional fields and
 *   backend-safe state transitions on mode changes
 * - Advanced configuration accordion (`unicode_normalization`, `allow_overlapping`, `doc_column`)
 *
 * Save-button readiness is driven via `saveValidation.ts` (`OPERATOR_VALUE_VALIDATORS`).
 */

import { useCallback, type ChangeEvent, type JSX } from 'react';
import { useIntl, type MessageDescriptor } from 'react-intl';
import {
  Accordion,
  AccordionItem,
  DefinitionTooltip,
  Dropdown,
  InlineNotification,
  TextInput,
  Toggle,
} from '@carbon/react';
import { ListInput, RequiredParamTooltip } from '@/components/common';
import { NodeOperator } from '@/constants/operators';
import type { ElyraController, OperatorFeature, OperatorMetadata } from '@/types';
import {
  KEYWORD_COUNT_ATTRIBUTE as ATTR,
  KEYWORD_COUNT_DEFAULTS,
  KEYWORD_COUNT_LIMITS,
  MATCH_MODES,
  SNOWBALL_LANGUAGES,
  UNICODE_NORMALIZATION_FORMS,
  type MatchMode,
  type SnowballLanguage,
  type UnicodeNormalizationForm,
} from './constants';
import {
  isDocColumnValid,
  isValidMatchMode,
  isValidSnowballLanguage,
  isValidUnicodeNormalization,
  validateKeywordCandidate,
  validateKeywordList,
  validateLemmatizerModel,
  validateModeConstraints,
  type KeywordCandidateError,
  type KeywordListError,
} from './keywordCountValidation';
import { messages } from './KeywordCount.messages';
import common from '../../CommonPropertiesPanel.module.scss';

const MATCH_MODE_MESSAGES: Record<MatchMode, MessageDescriptor> = {
  literal: messages.matchModeLiteral,
  stem: messages.matchModeStem,
  lemma: messages.matchModeLemma,
};

const UNICODE_FORM_MESSAGES: Record<UnicodeNormalizationForm, MessageDescriptor> = {
  NFC: messages.unicodeNfc,
  NFKC: messages.unicodeNfkc,
  none: messages.unicodeNone,
};

const LANGUAGE_MESSAGES: Record<SnowballLanguage, MessageDescriptor> = {
  arabic: messages.langArabic,
  danish: messages.langDanish,
  dutch: messages.langDutch,
  english: messages.langEnglish,
  finnish: messages.langFinnish,
  french: messages.langFrench,
  german: messages.langGerman,
  hungarian: messages.langHungarian,
  italian: messages.langItalian,
  norwegian: messages.langNorwegian,
  portuguese: messages.langPortuguese,
  romanian: messages.langRomanian,
  russian: messages.langRussian,
  spanish: messages.langSpanish,
  swedish: messages.langSwedish,
};

interface KeywordCountPanelBodyProps {
  controller: ElyraController;
}

export function KeywordCountPanelBody({
  controller,
}: KeywordCountPanelBodyProps): JSX.Element {
  const intl = useIntl();

  const appData = controller.getAppData();
  const isReadOnly = appData.readOnly === true;
  const operatorMetadata = (appData.operatorMetadata ?? {}) as Record<string, OperatorMetadata>;
  const nodeAttributes: Record<string, OperatorFeature> =
    operatorMetadata[NodeOperator.KEYWORD_COUNT]?.attributes ?? {};

  // ── Read persisted values from Elyra controller ───────────────────────────
  const rawKeywords = controller.getPropertyValue({ name: ATTR.KEYWORDS });
  const keywords: string[] = Array.isArray(rawKeywords)
    ? (rawKeywords as string[])
    : [];

  const rawMatchMode = controller.getPropertyValue({ name: ATTR.MATCH_MODE });
  const matchMode: MatchMode = isValidMatchMode(rawMatchMode)
    ? rawMatchMode
    : KEYWORD_COUNT_DEFAULTS.MATCH_MODE;

  const rawCaseSensitive = controller.getPropertyValue({ name: ATTR.CASE_SENSITIVE });
  const caseSensitive: boolean =
    typeof rawCaseSensitive === 'boolean'
      ? rawCaseSensitive
      : KEYWORD_COUNT_DEFAULTS.CASE_SENSITIVE;

  const rawWholeWord = controller.getPropertyValue({ name: ATTR.WHOLE_WORD });
  const wholeWord: boolean =
    typeof rawWholeWord === 'boolean'
      ? rawWholeWord
      : KEYWORD_COUNT_DEFAULTS.WHOLE_WORD;

  const rawLanguage = controller.getPropertyValue({ name: ATTR.LANGUAGE });
  const language: SnowballLanguage = isValidSnowballLanguage(rawLanguage)
    ? rawLanguage
    : KEYWORD_COUNT_DEFAULTS.LANGUAGE;

  const rawLemmatizerModel = controller.getPropertyValue({ name: ATTR.LEMMATIZER_MODEL });
  const lemmatizerModel: string =
    typeof rawLemmatizerModel === 'string' ? rawLemmatizerModel : '';

  const rawUnicodeNorm = controller.getPropertyValue({ name: ATTR.UNICODE_NORMALIZATION });
  const unicodeNormalization: UnicodeNormalizationForm = isValidUnicodeNormalization(rawUnicodeNorm)
    ? rawUnicodeNorm
    : KEYWORD_COUNT_DEFAULTS.UNICODE_NORMALIZATION;

  const rawAllowOverlapping = controller.getPropertyValue({ name: ATTR.ALLOW_OVERLAPPING });
  const allowOverlapping: boolean =
    typeof rawAllowOverlapping === 'boolean'
      ? rawAllowOverlapping
      : KEYWORD_COUNT_DEFAULTS.ALLOW_OVERLAPPING;

  const rawDocColumn = controller.getPropertyValue({ name: ATTR.DOC_COLUMN });
  const docColumn: string =
    typeof rawDocColumn === 'string'
      ? rawDocColumn
      : ((nodeAttributes[ATTR.DOC_COLUMN]?.default as string | undefined) ??
        KEYWORD_COUNT_DEFAULTS.DOC_COLUMN);

  // ── Available dropdown options (metadata-first where provided) ───────────
  const metaMatchModes = nodeAttributes[ATTR.MATCH_MODE]?.valid_values?.filter(isValidMatchMode);
  const matchModeItems: MatchMode[] =
    metaMatchModes && metaMatchModes.length > 0 ? metaMatchModes : [...MATCH_MODES];

  const metaUnicodeForms = nodeAttributes[ATTR.UNICODE_NORMALIZATION]?.valid_values?.filter(
    isValidUnicodeNormalization
  );
  const unicodeFormItems: UnicodeNormalizationForm[] =
    metaUnicodeForms && metaUnicodeForms.length > 0
      ? metaUnicodeForms
      : [...UNICODE_NORMALIZATION_FORMS];

  const metaLanguages = nodeAttributes[ATTR.LANGUAGE]?.valid_values?.filter(
    isValidSnowballLanguage
  );
  const languageItems: SnowballLanguage[] =
    metaLanguages && metaLanguages.length > 0 ? metaLanguages : [...SNOWBALL_LANGUAGES];

  // ── Validation state ─────────────────────────────────────────────────────
  const formatCandidateError = useCallback(
    (err: KeywordCandidateError): string => {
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
    },
    [intl]
  );

  const formatListError = useCallback(
    (err: KeywordListError): string => {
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
    },
    [intl]
  );

  const validateCandidate = useCallback(
    (candidate: string, currentItems: string[]): string | null => {
      const err = validateKeywordCandidate(candidate, currentItems, {
        matchMode,
        caseSensitive,
        unicodeNormalization,
      });
      return err ? formatCandidateError(err) : null;
    },
    [matchMode, caseSensitive, unicodeNormalization, formatCandidateError]
  );

  const listError = validateKeywordList(rawKeywords, {
    matchMode,
    caseSensitive,
    unicodeNormalization,
  });

  const modeConstraintError = validateModeConstraints({
    [ATTR.MATCH_MODE]: rawMatchMode,
    [ATTR.CASE_SENSITIVE]: rawCaseSensitive,
    [ATTR.WHOLE_WORD]: rawWholeWord,
    [ATTR.LANGUAGE]: rawLanguage,
    [ATTR.LEMMATIZER_MODEL]: rawLemmatizerModel,
    [ATTR.UNICODE_NORMALIZATION]: rawUnicodeNorm,
  });

  const lemmatizerError = validateLemmatizerModel(matchMode, rawLemmatizerModel);
  const lemmatizerErrorText =
    lemmatizerError === 'required'
      ? intl.formatMessage(messages.lemmatizerModelRequiredError)
      : lemmatizerError === 'invalid_identifier'
        ? intl.formatMessage(messages.lemmatizerModelInvalidError)
        : undefined;

  const docColumnInvalid = !isDocColumnValid(rawDocColumn);

  // ── Handlers ─────────────────────────────────────────────────────────────
  const handleKeywordsChange = useCallback(
    (updated: string[]): void => {
      controller.updatePropertyValue({ name: ATTR.KEYWORDS }, updated);
    },
    [controller]
  );

  const handleMatchModeChange = useCallback(
    ({ selectedItem }: { selectedItem: MatchMode | null }): void => {
      if (!selectedItem) {
        return;
      }
      controller.updatePropertyValue({ name: ATTR.MATCH_MODE }, selectedItem);

      // Clear lemmatizer_model when leaving lemma (undefined, never '')
      if (selectedItem !== 'lemma') {
        controller.updatePropertyValue({ name: ATTR.LEMMATIZER_MODEL }, undefined);
      }

      // Reset literal-only booleans to backend-required values (never null)
      if (selectedItem === 'stem' || selectedItem === 'lemma') {
        controller.updatePropertyValue({ name: ATTR.CASE_SENSITIVE }, false);
        controller.updatePropertyValue({ name: ATTR.WHOLE_WORD }, true);
      } else {
        // Ensure valid booleans when entering literal mode
        controller.updatePropertyValue(
          { name: ATTR.CASE_SENSITIVE },
          typeof rawCaseSensitive === 'boolean'
            ? rawCaseSensitive
            : KEYWORD_COUNT_DEFAULTS.CASE_SENSITIVE
        );
        controller.updatePropertyValue(
          { name: ATTR.WHOLE_WORD },
          typeof rawWholeWord === 'boolean' ? rawWholeWord : KEYWORD_COUNT_DEFAULTS.WHOLE_WORD
        );
      }

      // Ensure valid Snowball language when entering stem mode
      if (selectedItem === 'stem' && !isValidSnowballLanguage(rawLanguage)) {
        controller.updatePropertyValue({ name: ATTR.LANGUAGE }, KEYWORD_COUNT_DEFAULTS.LANGUAGE);
      }
    },
    [controller, rawCaseSensitive, rawWholeWord, rawLanguage]
  );

  const handleLanguageChange = useCallback(
    ({ selectedItem }: { selectedItem: SnowballLanguage | null }): void => {
      if (selectedItem) {
        controller.updatePropertyValue({ name: ATTR.LANGUAGE }, selectedItem);
      }
    },
    [controller]
  );

  const handleUnicodeNormChange = useCallback(
    ({ selectedItem }: { selectedItem: UnicodeNormalizationForm | null }): void => {
      if (selectedItem) {
        controller.updatePropertyValue({ name: ATTR.UNICODE_NORMALIZATION }, selectedItem);
      }
    },
    [controller]
  );

  return (
    <div className={common.commonPropertiesPanelBody}>
      {/* ── Keywords list ───────────────────────────────────────────────── */}
      <div className={common.formField}>
        <div className={common.labelWithTooltip}>
          <RequiredParamTooltip
            paramId={ATTR.KEYWORDS}
            nodeAttributes={nodeAttributes}
            definition={
              nodeAttributes[ATTR.KEYWORDS]?.description ??
              intl.formatMessage(messages.keywordsDescription)
            }
          >
            {intl.formatMessage(messages.keywords)}
          </RequiredParamTooltip>
        </div>

        <ListInput
          id="keyword-count-keywords"
          items={keywords}
          onChange={handleKeywordsChange}
          labelText={intl.formatMessage(messages.keywords)}
          tableTitle={intl.formatMessage(messages.keywordsTableTitle)}
          placeholder={intl.formatMessage(messages.keywordsPlaceholder)}
          helperText={intl.formatMessage(messages.keywordsHelperText, {
            count: keywords.length,
            max: KEYWORD_COUNT_LIMITS.MAX_KEYWORDS,
          })}
          maxItems={KEYWORD_COUNT_LIMITS.MAX_KEYWORDS}
          maxItemsHelperText={intl.formatMessage(messages.keywordsCapacityReached, {
            max: KEYWORD_COUNT_LIMITS.MAX_KEYWORDS,
          })}
          trimOnCommit={false}
          commitOnComma={false}
          disabled={isReadOnly}
          validateItem={validateCandidate}
        />

        {listError !== null && (
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            title={intl.formatMessage(messages.listErrorTitle)}
            subtitle={formatListError(listError)}
          />
        )}
      </div>

      {/* ── Match mode ──────────────────────────────────────────────────── */}
      <div className={common.formField}>
        <div className={common.labelWithTooltip}>
          <RequiredParamTooltip
            paramId={ATTR.MATCH_MODE}
            nodeAttributes={nodeAttributes}
            definition={
              nodeAttributes[ATTR.MATCH_MODE]?.description ??
              intl.formatMessage(messages.matchModeDescription)
            }
          >
            {intl.formatMessage(messages.matchMode)}
          </RequiredParamTooltip>
        </div>
        <Dropdown
          id="keyword-count-match-mode"
          titleText={intl.formatMessage(messages.matchMode)}
          hideLabel
          disabled={isReadOnly}
          label={intl.formatMessage(messages.selectMatchMode)}
          items={matchModeItems}
          selectedItem={matchMode}
          itemToString={(item: MatchMode | null) =>
            item ? intl.formatMessage(MATCH_MODE_MESSAGES[item]) : ''
          }
          onChange={handleMatchModeChange}
        />

        {modeConstraintError !== null && (
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            title={intl.formatMessage(messages.modeConstraintErrorTitle)}
            subtitle={intl.formatMessage(messages.modeConstraintErrorSubtitle)}
          />
        )}
      </div>

      {/* ── Mode-specific controls: Literal ─────────────────────────────── */}
      {matchMode === 'literal' && (
        <div className={common.toggleRow}>
          <div className={common.formField}>
            <div className={common.labelWithTooltip}>
              <RequiredParamTooltip
                paramId={ATTR.CASE_SENSITIVE}
                nodeAttributes={nodeAttributes}
                definition={
                  nodeAttributes[ATTR.CASE_SENSITIVE]?.description ??
                  intl.formatMessage(messages.caseSensitiveDescription)
                }
              >
                {intl.formatMessage(messages.caseSensitive)}
              </RequiredParamTooltip>
            </div>
            <Toggle
              id="keyword-count-case-sensitive"
              labelText={intl.formatMessage(messages.caseSensitive)}
              hideLabel
              disabled={isReadOnly}
              labelA={intl.formatMessage(messages.off)}
              labelB={intl.formatMessage(messages.on)}
              toggled={caseSensitive}
              onToggle={(checked: boolean) => {
                controller.updatePropertyValue({ name: ATTR.CASE_SENSITIVE }, checked);
              }}
            />
          </div>

          <div className={common.formField}>
            <div className={common.labelWithTooltip}>
              <RequiredParamTooltip
                paramId={ATTR.WHOLE_WORD}
                nodeAttributes={nodeAttributes}
                definition={
                  nodeAttributes[ATTR.WHOLE_WORD]?.description ??
                  intl.formatMessage(messages.wholeWordDescription)
                }
              >
                {intl.formatMessage(messages.wholeWord)}
              </RequiredParamTooltip>
            </div>
            <Toggle
              id="keyword-count-whole-word"
              labelText={intl.formatMessage(messages.wholeWord)}
              hideLabel
              disabled={isReadOnly}
              labelA={intl.formatMessage(messages.off)}
              labelB={intl.formatMessage(messages.on)}
              toggled={wholeWord}
              onToggle={(checked: boolean) => {
                controller.updatePropertyValue({ name: ATTR.WHOLE_WORD }, checked);
              }}
            />
          </div>
        </div>
      )}

      {/* ── Mode-specific controls: Stem ────────────────────────────────── */}
      {matchMode === 'stem' && (
        <div className={common.formField}>
          <div className={common.labelWithTooltip}>
            <RequiredParamTooltip
              paramId={ATTR.LANGUAGE}
              nodeAttributes={nodeAttributes}
              definition={
                nodeAttributes[ATTR.LANGUAGE]?.description ??
                intl.formatMessage(messages.languageDescription)
              }
            >
              {intl.formatMessage(messages.language)}
            </RequiredParamTooltip>
          </div>
          <Dropdown
            id="keyword-count-language"
            titleText={intl.formatMessage(messages.language)}
            hideLabel
            disabled={isReadOnly}
            label={intl.formatMessage(messages.selectLanguage)}
            items={languageItems}
            selectedItem={language}
            itemToString={(item: SnowballLanguage | null) =>
              item ? intl.formatMessage(LANGUAGE_MESSAGES[item]) : ''
            }
            onChange={handleLanguageChange}
          />
        </div>
      )}

      {/* ── Mode-specific controls: Lemma ───────────────────────────────── */}
      {matchMode === 'lemma' && (
        <>
          <div className={common.formField}>
            <div className={common.labelWithTooltip}>
              <DefinitionTooltip
                definition={
                  nodeAttributes[ATTR.LEMMATIZER_MODEL]?.description ??
                  intl.formatMessage(messages.lemmatizerModelDescription)
                }
                openOnHover
                align="right"
              >
                {intl.formatMessage(messages.lemmatizerModelRequiredLabel)}
              </DefinitionTooltip>
            </div>
            <TextInput
              id="keyword-count-lemmatizer-model"
              labelText={intl.formatMessage(messages.lemmatizerModel)}
              hideLabel
              disabled={isReadOnly}
              placeholder={intl.formatMessage(messages.lemmatizerModelPlaceholder)}
              value={lemmatizerModel}
              onChange={(e: ChangeEvent<HTMLInputElement>) => {
                controller.updatePropertyValue({ name: ATTR.LEMMATIZER_MODEL }, e.target.value);
              }}
              invalid={lemmatizerError !== null}
              invalidText={lemmatizerErrorText}
            />
          </div>

          <InlineNotification
            kind="info"
            lowContrast
            hideCloseButton
            title={intl.formatMessage(messages.lemmaNoteTitle)}
            subtitle={intl.formatMessage(messages.lemmaNoteSubtitle)}
          />
        </>
      )}

      {/* ── Advanced configuration accordion ────────────────────────────── */}
      <Accordion className={common.fullWidthAccordion}>
        <AccordionItem title={intl.formatMessage(messages.advancedConfig)}>
          <div className={common.accordionContent}>
            {/* Unicode normalization */}
            <div className={common.formField}>
              <div className={common.labelWithTooltip}>
                <RequiredParamTooltip
                  paramId={ATTR.UNICODE_NORMALIZATION}
                  nodeAttributes={nodeAttributes}
                  definition={
                    nodeAttributes[ATTR.UNICODE_NORMALIZATION]?.description ??
                    intl.formatMessage(messages.unicodeNormalizationDescription)
                  }
                >
                  {intl.formatMessage(messages.unicodeNormalization)}
                </RequiredParamTooltip>
              </div>
              <Dropdown
                id="keyword-count-unicode-normalization"
                titleText={intl.formatMessage(messages.unicodeNormalization)}
                hideLabel
                disabled={isReadOnly}
                label={intl.formatMessage(messages.selectUnicodeNormalization)}
                items={unicodeFormItems}
                selectedItem={unicodeNormalization}
                itemToString={(item: UnicodeNormalizationForm | null) =>
                  item ? intl.formatMessage(UNICODE_FORM_MESSAGES[item]) : ''
                }
                onChange={handleUnicodeNormChange}
              />
            </div>

            {/* Allow overlapping */}
            <div className={common.formField}>
              <div className={common.labelWithTooltip}>
                <RequiredParamTooltip
                  paramId={ATTR.ALLOW_OVERLAPPING}
                  nodeAttributes={nodeAttributes}
                  definition={
                    nodeAttributes[ATTR.ALLOW_OVERLAPPING]?.description ??
                    intl.formatMessage(messages.allowOverlappingDescription)
                  }
                >
                  {intl.formatMessage(messages.allowOverlapping)}
                </RequiredParamTooltip>
              </div>
              <Toggle
                id="keyword-count-allow-overlapping"
                labelText={intl.formatMessage(messages.allowOverlapping)}
                hideLabel
                disabled={isReadOnly}
                labelA={intl.formatMessage(messages.off)}
                labelB={intl.formatMessage(messages.on)}
                toggled={allowOverlapping}
                onToggle={(checked: boolean) => {
                  controller.updatePropertyValue({ name: ATTR.ALLOW_OVERLAPPING }, checked);
                }}
              />
            </div>

            {/* Document content column */}
            <div className={common.formField}>
              <div className={common.labelWithTooltip}>
                <RequiredParamTooltip
                  paramId={ATTR.DOC_COLUMN}
                  nodeAttributes={nodeAttributes}
                  definition={
                    nodeAttributes[ATTR.DOC_COLUMN]?.description ??
                    intl.formatMessage(messages.docColumnDescription)
                  }
                >
                  {intl.formatMessage(messages.docColumn)}
                </RequiredParamTooltip>
              </div>
              <TextInput
                id="keyword-count-doc-column"
                labelText={intl.formatMessage(messages.docColumn)}
                hideLabel
                disabled={isReadOnly}
                value={docColumn}
                onChange={(e: ChangeEvent<HTMLInputElement>) => {
                  controller.updatePropertyValue({ name: ATTR.DOC_COLUMN }, e.target.value);
                }}
                invalid={docColumnInvalid}
                invalidText={
                  docColumnInvalid
                    ? intl.formatMessage(messages.docColumnRequiredError)
                    : undefined
                }
              />
            </div>
          </div>
        </AccordionItem>
      </Accordion>
    </div>
  );
}
