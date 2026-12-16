# Tasks

## 1. Palette, Icon & Node Suggestion Registration

- [x] 1.1 [frontend] Add `KEYWORD_COUNT: 'keyword_count'` constant in `frontend/src/constants/operators.ts`
- [x] 1.2 [frontend] Add display label and description for `NodeOperator.KEYWORD_COUNT` in `frontend/src/constants/operatorLabels.ts`
- [x] 1.3 [frontend] Map `NodeOperator.KEYWORD_COUNT` to the `CharacterPatterns` Carbon icon in `frontend/src/utils/paletteEnhancer.tsx`
- [x] 1.4 [frontend] Register `keyword_count` under the `Functional` category in `frontend/src/data/operatorPalette.json` with 1 input (`keyword_count_inPort`) and 1 output (`keyword_count_outPort`) port
- [x] 1.5 [frontend] Add `NodeOperator.KEYWORD_COUNT` to `ALL_OPS` and appropriate `OPERATOR_SUCCESSORS` entries in `frontend/src/constants/nodeSuggestion.ts`

## 2. Shared `ListInput` Extensions

- [x] 2.1 [frontend] Extend `frontend/src/components/common/ListInput/ListInput.tsx` with optional, backwards-compatible props: `validateItem`, `maxItems`, `maxItemsHelperText`, `trimOnCommit` (default `true`), and `commitOnComma` (default `true`), ensuring row Remove buttons remain enabled when `maxItems` is reached
- [x] 2.2 [frontend] Add unit tests for the new `ListInput` props (custom validation rejection/clearing, `trimOnCommit={false}`, `commitOnComma={false}`, `maxItems` capacity gating and item removal)

## 3. Parameter Definitions, Validation & Custom Panel Implementation

- [x] 3.1 [frontend] Create `frontend/public/parameterDefs/keyword_count_paramDef.json` declaring parameters (`keywords` with `"type": "array", "default": []`, `match_mode`, `case_sensitive`, `whole_word`, `language`, `lemmatizer_model`, `unicode_normalization`, `allow_overlapping`, `doc_column`, and `output_features_to_drop` with `"type": "array", "default": []`) and routing to `common_properties_panel`
- [x] 3.2 [frontend] Create `frontend/src/components/PropertiesPanel/CustomPanels/KeywordCount/constants.ts` defining attribute keys, defaults, match modes, Unicode normalization options, the 15 supported Snowball languages, boundary limits (20 / 50 / 1,000), and the `lemmatizer_model` identifier regex
- [x] 3.3 [frontend] Create `frontend/src/components/PropertiesPanel/CustomPanels/KeywordCount/keywordCountValidation.ts` implementing pure code-point-aware validation helpers (single-keyword candidate validation, full keyword-list validation including normalized code points and literal case-insensitive collisions, `lemmatizer_model` identifier check, `doc_column` non-blank check, and `hasInvalidKeywordCountConfig`)
- [x] 3.4 [frontend] Register `[NodeOperator.KEYWORD_COUNT]: hasInvalidKeywordCountConfig` in `OPERATOR_VALUE_VALIDATORS` in `frontend/src/components/PropertiesPanel/saveValidation.ts`
- [x] 3.5 [frontend] Create `frontend/src/components/PropertiesPanel/CustomPanels/KeywordCount/KeywordCount.messages.ts` with `defineMessages()` definitions (`src.components.PropertiesPanel.CustomPanels.KeywordCount.*`, ICU placeholders for dynamic limits) for all labels, option labels, helper texts, notices, and validation errors
- [x] 3.6 [frontend] Implement `KeywordCountPanelBody` in `frontend/src/components/PropertiesPanel/CustomPanels/KeywordCount/KeywordCount.tsx` (and barrel `index.ts`) with:
  - Extended `ListInput` (`trimOnCommit={false}`, `commitOnComma={false}`, `maxItems={20}`, `validateItem`) plus inline error notification for pre-existing invalid/colliding lists
  - `match_mode` dropdown with conditional sub-panels (`literal`, `stem`, `lemma` + pre-installed model / micro-batch memory `InlineNotification`)
  - Backend-safe mode-switch state transitions (clearing `lemmatizer_model` to `undefined`, resetting `case_sensitive: false` and `whole_word: true` on entering `stem`/`lemma`, defaulting `language` on entering `stem`)
  - Advanced configuration accordion (`unicode_normalization`, `allow_overlapping`, `doc_column`)
  - Full keyboard accessibility and read-only mode compatibility
- [x] 3.7 [frontend] Register `KeywordCountPanelBody` in `OPERATOR_PANEL_MAP` in `frontend/src/components/PropertiesPanel/CommonPropertiesPanel.tsx` and export from `frontend/src/components/PropertiesPanel/CustomPanels/index.ts`
- [x] 3.8 [frontend] Run `npm run extract:messages` in `frontend/` to update `frontend/src/i18n/messages_en.json`

## 4. Testing & Verification

- [x] 4.1 [frontend] Add unit tests for `keywordCountValidation.ts` and `saveValidation.ts` covering Unicode code-point counting, NFC/NFKC normalization expansion, literal case-insensitive collisions, `lemmatizer_model` identifier validation, and blank `doc_column`
- [x] 4.2 [frontend] Add unit tests for `KeywordCount` panel component (using `renderWithProviders`) covering mode switching & parameter sanitization, keyword list validation & comma phrases, 20-item capacity & removal, pre-existing invalid configs, read-only mode, and accessibility
- [x] 4.3 [frontend] Run `npm run lint && npx tsc --noEmit && npm test && npm run build` in `frontend/` and verify zero errors or warnings
