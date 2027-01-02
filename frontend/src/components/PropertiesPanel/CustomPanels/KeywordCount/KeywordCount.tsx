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
 * Operator attribute metadata is read from Redux via `useAppSelector(selectOperatorMetadata)`.
 * Save-button readiness is driven via `saveValidation.ts` (`OPERATOR_VALUE_VALIDATORS`).
 */

import { useCallback, type ChangeEvent, type JSX, type ReactNode } from 'react';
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
import { useAppSelector } from '@/hooks';
import { selectOperatorMetadata } from '@/selectors';
import type { ElyraController, OperatorFeature } from '@/types';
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
} from './keywordCountValidation';
import {
  formatKeywordCandidateError,
  formatKeywordListError,
} from './formatKeywordCountErrors';
import { messages } from './KeywordCount.messages';
import { ReadOnlyFieldValue } from '../shared';
import { usePropertiesPanelReadOnly } from '../../PropertiesPanelContext';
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

interface ParamFieldProps {
  paramId: string;
  nodeAttributes: Record<string, OperatorFeature>;
  label: string;
  fallbackDefinition: string;
  children: ReactNode;
}

function ParamField({
  paramId,
  nodeAttributes,
  label,
  fallbackDefinition,
  children,
}: ParamFieldProps): JSX.Element {
  return (
    <div className={common.formField}>
      <div className={common.labelWithTooltip}>
        <RequiredParamTooltip
          paramId={paramId}
          nodeAttributes={nodeAttributes}
          definition={nodeAttributes[paramId]?.description ?? fallbackDefinition}
        >
          {label}
        </RequiredParamTooltip>
      </div>
      {children}
    </div>
  );
}

/** Converts possibly malformed runtime array entries to safe display strings. */
function toSafeKeywordList(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.map((entry: unknown) =>
    typeof entry === 'string' ? entry : (JSON.stringify(entry) ?? String(entry))
  );
}

interface KeywordCountPanelBodyProps {
  controller: ElyraController;
}

export function KeywordCountPanelBody({
  controller,
}: KeywordCountPanelBodyProps): JSX.Element {
  const intl = useIntl();

  const { readOnly: isReadOnly } = usePropertiesPanelReadOnly(controller);
  const operatorMetadata = useAppSelector(selectOperatorMetadata);
  const nodeAttributes: Record<string, OperatorFeature> =
    operatorMetadata[NodeOperator.KEYWORD_COUNT]?.attributes ?? {};

  // ── Metadata-first defaults ──────────────────────────────────────────────
  const metaMatchModeDefault = nodeAttributes[ATTR.MATCH_MODE]?.default;
  const defaultMatchMode: MatchMode = isValidMatchMode(metaMatchModeDefault)
    ? metaMatchModeDefault
    : KEYWORD_COUNT_DEFAULTS.MATCH_MODE;

  const metaCaseSensitiveDefault = nodeAttributes[ATTR.CASE_SENSITIVE]?.default;
  const defaultCaseSensitive: boolean =
    typeof metaCaseSensitiveDefault === 'boolean'
      ? metaCaseSensitiveDefault
      : KEYWORD_COUNT_DEFAULTS.CASE_SENSITIVE;

  const metaWholeWordDefault = nodeAttributes[ATTR.WHOLE_WORD]?.default;
  const defaultWholeWord: boolean =
    typeof metaWholeWordDefault === 'boolean'
      ? metaWholeWordDefault
      : KEYWORD_COUNT_DEFAULTS.WHOLE_WORD;

  const metaLanguageDefault = nodeAttributes[ATTR.LANGUAGE]?.default;
  const defaultLanguage: SnowballLanguage = isValidSnowballLanguage(metaLanguageDefault)
    ? metaLanguageDefault
    : KEYWORD_COUNT_DEFAULTS.LANGUAGE;

  const metaUnicodeNormDefault = nodeAttributes[ATTR.UNICODE_NORMALIZATION]?.default;
  const defaultUnicodeNorm: UnicodeNormalizationForm = isValidUnicodeNormalization(
    metaUnicodeNormDefault
  )
    ? metaUnicodeNormDefault
    : KEYWORD_COUNT_DEFAULTS.UNICODE_NORMALIZATION;

  const metaAllowOverlappingDefault = nodeAttributes[ATTR.ALLOW_OVERLAPPING]?.default;
  const defaultAllowOverlapping: boolean =
    typeof metaAllowOverlappingDefault === 'boolean'
      ? metaAllowOverlappingDefault
      : KEYWORD_COUNT_DEFAULTS.ALLOW_OVERLAPPING;

  const metaDocColumnDefault = nodeAttributes[ATTR.DOC_COLUMN]?.default;
  const defaultDocColumn: string =
    typeof metaDocColumnDefault === 'string'
      ? metaDocColumnDefault
      : KEYWORD_COUNT_DEFAULTS.DOC_COLUMN;

  // ── Read persisted values from Elyra controller ───────────────────────────
  const rawKeywords = controller.getPropertyValue({ name: ATTR.KEYWORDS });
  const keywords = toSafeKeywordList(rawKeywords);

  const rawMatchMode = controller.getPropertyValue({ name: ATTR.MATCH_MODE });
  const matchMode: MatchMode = isValidMatchMode(rawMatchMode) ? rawMatchMode : defaultMatchMode;

  const rawCaseSensitive = controller.getPropertyValue({ name: ATTR.CASE_SENSITIVE });
  const caseSensitive: boolean =
    typeof rawCaseSensitive === 'boolean' ? rawCaseSensitive : defaultCaseSensitive;

  const rawWholeWord = controller.getPropertyValue({ name: ATTR.WHOLE_WORD });
  const wholeWord: boolean =
    typeof rawWholeWord === 'boolean' ? rawWholeWord : defaultWholeWord;

  const rawLanguage = controller.getPropertyValue({ name: ATTR.LANGUAGE });
  const language: SnowballLanguage = isValidSnowballLanguage(rawLanguage)
    ? rawLanguage
    : defaultLanguage;

  const rawLemmatizerModel = controller.getPropertyValue({ name: ATTR.LEMMATIZER_MODEL });
  const lemmatizerModel: string =
    typeof rawLemmatizerModel === 'string' ? rawLemmatizerModel : '';

  const rawUnicodeNorm = controller.getPropertyValue({ name: ATTR.UNICODE_NORMALIZATION });
  const unicodeNormalization: UnicodeNormalizationForm = isValidUnicodeNormalization(rawUnicodeNorm)
    ? rawUnicodeNorm
    : defaultUnicodeNorm;

  const rawAllowOverlapping = controller.getPropertyValue({ name: ATTR.ALLOW_OVERLAPPING });
  const allowOverlapping: boolean =
    typeof rawAllowOverlapping === 'boolean' ? rawAllowOverlapping : defaultAllowOverlapping;

  const rawDocColumn = controller.getPropertyValue({ name: ATTR.DOC_COLUMN });
  const docColumn: string = typeof rawDocColumn === 'string' ? rawDocColumn : defaultDocColumn;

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
  const validateCandidate = useCallback(
    (candidate: string, currentItems: string[]): string | null => {
      const err = validateKeywordCandidate(candidate, currentItems, {
        matchMode,
        caseSensitive,
        unicodeNormalization,
      });
      return err ? formatKeywordCandidateError(intl, err) : null;
    },
    [intl, matchMode, caseSensitive, unicodeNormalization]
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
      if (isReadOnly) {
        return;
      }
      controller.updatePropertyValue({ name: ATTR.KEYWORDS }, updated);
    },
    [controller, isReadOnly]
  );

  const handleMatchModeChange = useCallback(
    ({ selectedItem }: { selectedItem: MatchMode | null }): void => {
      if (isReadOnly || !selectedItem) {
        return;
      }
      controller.updatePropertyValue({ name: ATTR.MATCH_MODE }, selectedItem);

      if (selectedItem !== 'lemma') {
        controller.updatePropertyValue({ name: ATTR.LEMMATIZER_MODEL }, undefined);
      }

      if (selectedItem === 'stem' || selectedItem === 'lemma') {
        controller.updatePropertyValue({ name: ATTR.CASE_SENSITIVE }, false);
        controller.updatePropertyValue({ name: ATTR.WHOLE_WORD }, true);
      } else {
        controller.updatePropertyValue(
          { name: ATTR.CASE_SENSITIVE },
          typeof rawCaseSensitive === 'boolean' ? rawCaseSensitive : defaultCaseSensitive
        );
        controller.updatePropertyValue(
          { name: ATTR.WHOLE_WORD },
          typeof rawWholeWord === 'boolean' ? rawWholeWord : defaultWholeWord
        );
      }

      if (selectedItem === 'stem' && !isValidSnowballLanguage(rawLanguage)) {
        controller.updatePropertyValue({ name: ATTR.LANGUAGE }, defaultLanguage);
      }
    },
    [
      controller,
      isReadOnly,
      rawCaseSensitive,
      rawWholeWord,
      rawLanguage,
      defaultCaseSensitive,
      defaultWholeWord,
      defaultLanguage,
    ]
  );

  const handleLanguageChange = useCallback(
    ({ selectedItem }: { selectedItem: SnowballLanguage | null }): void => {
      if (isReadOnly) {
        return;
      }
      if (selectedItem) {
        controller.updatePropertyValue({ name: ATTR.LANGUAGE }, selectedItem);
      }
    },
    [controller, isReadOnly]
  );

  const handleUnicodeNormChange = useCallback(
    ({ selectedItem }: { selectedItem: UnicodeNormalizationForm | null }): void => {
      if (isReadOnly) {
        return;
      }
      if (selectedItem) {
        controller.updatePropertyValue({ name: ATTR.UNICODE_NORMALIZATION }, selectedItem);
      }
    },
    [controller, isReadOnly]
  );

  const offLabel = intl.formatMessage(messages.off);
  const onLabel = intl.formatMessage(messages.on);

  return (
    <div className={common.commonPropertiesPanelBody}>
      {/* ── Keywords list ───────────────────────────────────────────────── */}
      <ParamField
        paramId={ATTR.KEYWORDS}
        nodeAttributes={nodeAttributes}
        label={intl.formatMessage(messages.keywords)}
        fallbackDefinition={intl.formatMessage(messages.keywordsDescription)}
      >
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
          readOnly={isReadOnly}
          validateItem={validateCandidate}
        />

        {listError !== null && (
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            title={intl.formatMessage(messages.listErrorTitle)}
            subtitle={formatKeywordListError(intl, listError)}
          />
        )}
      </ParamField>

      {/* ── Match mode ──────────────────────────────────────────────────── */}
      <ParamField
        paramId={ATTR.MATCH_MODE}
        nodeAttributes={nodeAttributes}
        label={intl.formatMessage(messages.matchMode)}
        fallbackDefinition={intl.formatMessage(messages.matchModeDescription)}
      >
        {isReadOnly ? (
          <ReadOnlyFieldValue
            id="keyword-count-match-mode"
            value={intl.formatMessage(MATCH_MODE_MESSAGES[matchMode])}
          />
        ) : (
          <Dropdown
            id="keyword-count-match-mode"
            titleText={intl.formatMessage(messages.matchMode)}
            hideLabel
            label={intl.formatMessage(messages.selectMatchMode)}
            items={matchModeItems}
            selectedItem={matchMode}
            itemToString={(item: MatchMode | null) =>
              item ? intl.formatMessage(MATCH_MODE_MESSAGES[item]) : ''
            }
            onChange={handleMatchModeChange}
          />
        )}

        {modeConstraintError !== null && (
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            title={intl.formatMessage(messages.modeConstraintErrorTitle)}
            subtitle={intl.formatMessage(messages.modeConstraintErrorSubtitle)}
          />
        )}
      </ParamField>

      {/* ── Mode-specific controls: Literal ─────────────────────────────── */}
      {matchMode === 'literal' && (
        <div className={common.toggleRow}>
          <ParamField
            paramId={ATTR.CASE_SENSITIVE}
            nodeAttributes={nodeAttributes}
            label={intl.formatMessage(messages.caseSensitive)}
            fallbackDefinition={intl.formatMessage(messages.caseSensitiveDescription)}
          >
            {isReadOnly ? (
              <ReadOnlyFieldValue
                id="keyword-count-case-sensitive"
                value={caseSensitive ? onLabel : offLabel}
              />
            ) : (
              <Toggle
                id="keyword-count-case-sensitive"
                labelText={intl.formatMessage(messages.caseSensitive)}
                hideLabel
                labelA={offLabel}
                labelB={onLabel}
                toggled={caseSensitive}
                onToggle={(checked: boolean) => {
                  if (isReadOnly) { return; }
                  controller.updatePropertyValue({ name: ATTR.CASE_SENSITIVE }, checked);
                }}
              />
            )}
          </ParamField>

          <ParamField
            paramId={ATTR.WHOLE_WORD}
            nodeAttributes={nodeAttributes}
            label={intl.formatMessage(messages.wholeWord)}
            fallbackDefinition={intl.formatMessage(messages.wholeWordDescription)}
          >
            {isReadOnly ? (
              <ReadOnlyFieldValue
                id="keyword-count-whole-word"
                value={wholeWord ? onLabel : offLabel}
              />
            ) : (
              <Toggle
                id="keyword-count-whole-word"
                labelText={intl.formatMessage(messages.wholeWord)}
                hideLabel
                labelA={offLabel}
                labelB={onLabel}
                toggled={wholeWord}
                onToggle={(checked: boolean) => {
                  if (isReadOnly) { return; }
                  controller.updatePropertyValue({ name: ATTR.WHOLE_WORD }, checked);
                }}
              />
            )}
          </ParamField>
        </div>
      )}

      {/* ── Mode-specific controls: Stem ────────────────────────────────── */}
      {matchMode === 'stem' && (
        <ParamField
          paramId={ATTR.LANGUAGE}
          nodeAttributes={nodeAttributes}
          label={intl.formatMessage(messages.language)}
          fallbackDefinition={intl.formatMessage(messages.languageDescription)}
        >
          {isReadOnly ? (
            <ReadOnlyFieldValue
              id="keyword-count-language"
              value={intl.formatMessage(LANGUAGE_MESSAGES[language])}
            />
          ) : (
            <Dropdown
              id="keyword-count-language"
              titleText={intl.formatMessage(messages.language)}
              hideLabel
              label={intl.formatMessage(messages.selectLanguage)}
              items={languageItems}
              selectedItem={language}
              itemToString={(item: SnowballLanguage | null) =>
                item ? intl.formatMessage(LANGUAGE_MESSAGES[item]) : ''
              }
              onChange={handleLanguageChange}
            />
          )}
        </ParamField>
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
            {isReadOnly ? (
              <ReadOnlyFieldValue id="keyword-count-lemmatizer-model" value={lemmatizerModel} />
            ) : (
              <TextInput
                id="keyword-count-lemmatizer-model"
                labelText={intl.formatMessage(messages.lemmatizerModel)}
                hideLabel
                placeholder={intl.formatMessage(messages.lemmatizerModelPlaceholder)}
                value={lemmatizerModel}
                onChange={(e: ChangeEvent<HTMLInputElement>) => {
                  if (isReadOnly) { return; }
                  controller.updatePropertyValue({ name: ATTR.LEMMATIZER_MODEL }, e.target.value);
                }}
                invalid={lemmatizerError !== null}
                invalidText={lemmatizerErrorText}
              />
            )}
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
            <ParamField
              paramId={ATTR.UNICODE_NORMALIZATION}
              nodeAttributes={nodeAttributes}
              label={intl.formatMessage(messages.unicodeNormalization)}
              fallbackDefinition={intl.formatMessage(messages.unicodeNormalizationDescription)}
            >
              {isReadOnly ? (
                <ReadOnlyFieldValue
                  id="keyword-count-unicode-normalization"
                  value={intl.formatMessage(UNICODE_FORM_MESSAGES[unicodeNormalization])}
                />
              ) : (
                <Dropdown
                  id="keyword-count-unicode-normalization"
                  titleText={intl.formatMessage(messages.unicodeNormalization)}
                  hideLabel
                  label={intl.formatMessage(messages.selectUnicodeNormalization)}
                  items={unicodeFormItems}
                  selectedItem={unicodeNormalization}
                  itemToString={(item: UnicodeNormalizationForm | null) =>
                    item ? intl.formatMessage(UNICODE_FORM_MESSAGES[item]) : ''
                  }
                  onChange={handleUnicodeNormChange}
                />
              )}
            </ParamField>

            <ParamField
              paramId={ATTR.ALLOW_OVERLAPPING}
              nodeAttributes={nodeAttributes}
              label={intl.formatMessage(messages.allowOverlapping)}
              fallbackDefinition={intl.formatMessage(messages.allowOverlappingDescription)}
            >
              {isReadOnly ? (
                <ReadOnlyFieldValue
                  id="keyword-count-allow-overlapping"
                  value={allowOverlapping ? onLabel : offLabel}
                />
              ) : (
                <Toggle
                  id="keyword-count-allow-overlapping"
                  labelText={intl.formatMessage(messages.allowOverlapping)}
                  hideLabel
                  labelA={offLabel}
                  labelB={onLabel}
                  toggled={allowOverlapping}
                  onToggle={(checked: boolean) => {
                    if (isReadOnly) { return; }
                    controller.updatePropertyValue({ name: ATTR.ALLOW_OVERLAPPING }, checked);
                  }}
                />
              )}
            </ParamField>

            <ParamField
              paramId={ATTR.DOC_COLUMN}
              nodeAttributes={nodeAttributes}
              label={intl.formatMessage(messages.docColumn)}
              fallbackDefinition={intl.formatMessage(messages.docColumnDescription)}
            >
              {isReadOnly ? (
                <ReadOnlyFieldValue id="keyword-count-doc-column" value={docColumn} />
              ) : (
                <TextInput
                  id="keyword-count-doc-column"
                  labelText={intl.formatMessage(messages.docColumn)}
                  hideLabel
                  value={docColumn}
                  onChange={(e: ChangeEvent<HTMLInputElement>) => {
                    if (isReadOnly) { return; }
                    controller.updatePropertyValue({ name: ATTR.DOC_COLUMN }, e.target.value);
                  }}
                  invalid={docColumnInvalid}
                  invalidText={
                    docColumnInvalid
                      ? intl.formatMessage(messages.docColumnRequiredError)
                      : undefined
                  }
                />
              )}
            </ParamField>
          </div>
        </AccordionItem>
      </Accordion>
    </div>
  );
}
