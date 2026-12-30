# Proposal: Add Keyword Count Operator UI Support

## Why
The backend introduces a built-in `keyword_count` operator (`KeywordCountOperator`) that performs deterministic, bounded lexical counting across documents using literal, stemmed, or lemmatized matching. To enable pipeline authors to configure and use this operator on the visual canvas, the frontend requires palette registration, node-suggestion wiring, shared `ListInput` validation/capacity extensions, save-readiness validation integration, and a dedicated properties panel with mode-specific field gating and client-side boundary validation.

## What Changes
- Register `keyword_count` as an execution node in the `Functional` category of the palette and wire it into `NodeOperator`, `OPERATOR_LABELS`, `paletteEnhancer.tsx`, and `nodeSuggestion.ts`.
- Define parameter definitions in `keyword_count_paramDef.json` (including `keywords` as an array parameter and `output_features_to_drop`) routing configuration to `common_properties_panel`.
- Extend the shared `ListInput` component with optional, backwards-compatible props (`validateItem`, `maxItems`, `maxItemsHelperText`, `trimOnCommit`, `commitOnComma`) so pre-commit keyword validation, comma-containing phrases, and 20-item capacity gating work cleanly without affecting existing callers.
- Implement `KeywordCountPanelBody` custom properties panel component with:
  - Bounded `ListInput` for 1–20 target keywords (max 50 Unicode code points each, max 1,000 combined Unicode code points before and after selected Unicode normalization, no leading/trailing whitespace, comma-safe entry, and literal case-insensitive/normalized collision checks).
  - Match mode selector (`literal`, `stem`, `lemma`) with conditional field visibility:
    - `literal`: `case_sensitive` toggle (default `false`) and `whole_word` toggle (default `true`).
    - `stem`: Snowball `language` dropdown (15 supported languages, default `english`).
    - `lemma`: Required `lemmatizer_model` package name text input validated against Python identifier syntax (`^[A-Za-z_][A-Za-z0-9_]*$`), plus an `InlineNotification` noting pre-installed spaCy model and micro-batching memory requirements.
  - Safe mode-switch state transitions that clear `lemmatizer_model` (`undefined`, never `""`) when leaving `lemma`, reset `case_sensitive: false` and `whole_word: true` (never `null`) when entering `stem` or `lemma`, and ensure a valid `language` when entering `stem`.
  - Advanced configuration accordion (`unicode_normalization`, `allow_overlapping`, `doc_column`).
  - Full i18n message definitions (`KeywordCount.messages.ts`) extracted to `frontend/src/i18n/messages_en.json`, accessibility compliance, and read-only mode support.
- Extract a pure `keywordCountValidation.ts` validator module and register `NodeOperator.KEYWORD_COUNT` in `saveValidation.ts` (`OPERATOR_VALUE_VALIDATORS`) so both `CommonPropertiesPanel` (on mount) and `CommonPropertiesWrapper` (on every property change) enforce Save button gating consistently while preserving read-only mode.

## Non-goals
- Backend implementation of `KeywordCountOperator` (already specified in `backend/keyword-count-operator` and implemented in `src/docpipe/core/operators/functional/keyword_count.py`).
- Configurable output column naming, format selection, or per-keyword output splitting (the operator output is fixed to `keyword_counts`).
- Downloading, discovering, or dynamically installing spaCy models or linguistic corpora from the browser or UI.
- Client-side linguistic stem/lemma equivalence checking (handled by backend flow validation).

## Capabilities

### Modified Capabilities
- `frontend/properties-panel`: Adds configuration form rendering, client-side keyword/model/`doc_column` validation, mode-dependent parameter gating and state sanitization, shared `saveValidation.ts` integration, and accessibility/localization for the `keyword_count` operator.
- `frontend/common/list-input`: Adds optional pre-commit validation (`validateItem`), input normalization/commit flags (`trimOnCommit`, `commitOnComma`), and item capacity enforcement (`maxItems`, `maxItemsHelperText`) while preserving existing default behavior.

## Impact
- **Layer**: Frontend-only.
- **Components & Design System**: `@carbon/react` (`Dropdown`, `TextInput`, `Toggle`, `Accordion`, `AccordionItem`, `InlineNotification`), `@carbon/icons-react` (`CharacterPatterns`), and shared `ListInput` and `RequiredParamTooltip`.
- **Routes / State**: No changes to routing under `/ui`, BFF proxy routes, or Redux state slices.
- **Affected Files**:
  - `frontend/src/data/operatorPalette.json`
  - `frontend/src/constants/operators.ts`
  - `frontend/src/constants/operatorLabels.ts`
  - `frontend/src/constants/nodeSuggestion.ts`
  - `frontend/src/utils/paletteEnhancer.tsx`
  - `frontend/public/parameterDefs/keyword_count_paramDef.json`
  - `frontend/src/components/common/ListInput/*`
  - `frontend/src/components/PropertiesPanel/saveValidation.ts`
  - `frontend/src/components/PropertiesPanel/CommonPropertiesPanel.tsx`
  - `frontend/src/components/PropertiesPanel/CustomPanels/index.ts`
  - `frontend/src/components/PropertiesPanel/CustomPanels/KeywordCount/*`
  - `frontend/src/i18n/messages_en.json` (generated via `npm run extract:messages`)
  - Unit tests for `ListInput`, `keywordCountValidation`, `saveValidation`, and `KeywordCount`
