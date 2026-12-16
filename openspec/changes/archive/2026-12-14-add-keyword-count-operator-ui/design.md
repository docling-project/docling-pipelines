# Design: Keyword Count Operator UI Integration

## Context
See `proposal.md` for motivation.
The `keyword_count` operator is registered in the backend ([keyword_count.py](../../../src/docpipe/core/operators/functional/keyword_count.py)) as a Functional operator with fixed single-column map output (`keyword_counts`) and strict fail-closed validation rules on keyword counts, Unicode code-point limits, identifier syntax, and mode-specific parameters.

Two backend/frontend integration details shape this design:
1. **`ElyraConverter._extract_node_config()` forwards `node.parameters` verbatim** (without stripping `None`). Setting boolean options (`case_sensitive`, `whole_word`) to `null` causes Python `ValueError: ... must be a boolean; got NoneType`, and setting `lemmatizer_model: ""` outside `lemma` mode fails `self._lemmatizer_model is not None`.
2. **Backend `get_metadata()` omits `valid_values` on `language`** (only listing the 15 Snowball languages in `description`), whereas `match_mode` and `unicode_normalization` expose `valid_values`. The frontend therefore defines the 15 Snowball languages statically in `KeywordCount/constants.ts` (falling back from metadata if `valid_values` is absent).
3. **`Canvas.tsx` `applyNodeDefaults()` stamps backend defaults on node drop**: `{ match_mode: 'literal', language: 'english', case_sensitive: false, whole_word: true, unicode_normalization: 'NFC', allow_overlapping: false, doc_column: 'content' }`. This is valid for `literal` mode (backend ignores `language` outside `stem` mode), and omits `keywords` so Save stays disabled until the user commits at least one keyword.

## Goals / Non-Goals

**Goals:**
- Provide full visual configuration of `keyword_count` within the Elyra Properties Panel.
- Extend `ListInput` cleanly with optional pre-commit validation, normalization/commit controls, and max-item capacity gating without changing default behavior for existing callers.
- Provide client-side validation for keyword limits (1–20 items, max 50 Unicode code points per keyword, max 1,000 combined Unicode code points before and after selected Unicode normalization, no leading/trailing whitespace, literal case-insensitive/normalized collisions), `lemmatizer_model` identifier format (`^[A-Za-z_][A-Za-z0-9_]*$`), and non-blank `doc_column`.
- Implement dynamic field gating and backend-safe parameter transitions on `match_mode` changes.
- Integrate Save button gating through the shared `saveValidation.ts` pipeline (`OPERATOR_VALUE_VALIDATORS`) so `CommonPropertiesPanel`, `CommonPropertiesWrapper`, and read-only mode stay completely consistent.
- Ensure full i18n catalogue compliance, keyboard accessibility, and read-only mode behavior.

**Non-Goals:**
- Free-form output renaming or multi-column decomposition.
- Downloading, discovering, or managing Python/spaCy packages from the frontend.
- Client-side Snowball stemming or spaCy lemmatization collision detection.

## Component Hierarchy & Carbon Primitives

```
KeywordCountPanelBody (Carbon SCSS Modules: CommonPropertiesPanel.module.scss)
 ├── FormField: Keywords
 │    ├── RequiredParamTooltip
 │    ├── ListInput (Shared Component — extended with validateItem, maxItems, trimOnCommit=false, commitOnComma=false)
 │    │    ├── TextInput (Carbon)
 │    │    ├── Button (Carbon, Add)
 │    │    └── DataTable / Pagination (Carbon, Committed Items; Remove buttons stay enabled at capacity)
 │    └── [when committed keywords contain pre-existing invalid/colliding entries]
 │         └── InlineNotification (Carbon, kind="error", lowContrast)
 ├── FormField: Match Mode
 │    ├── RequiredParamTooltip
 │    └── Dropdown (Carbon: literal | stem | lemma)
 ├── Conditional Mode Fields:
 │    ├── [match_mode === "literal"]
 │    │    ├── FormField: Case Sensitive (Toggle)
 │    │    └── FormField: Whole Word (Toggle)
 │    ├── [match_mode === "stem"]
 │    │    └── FormField: Language (Dropdown: 15 Snowball Languages)
 │    └── [match_mode === "lemma"]
 │         ├── FormField: Lemmatizer Model (TextInput, required, identifier-validated)
 │         └── InlineNotification (Carbon, kind="info", lowContrast — pre-installed model & micro-batch memory note)
 └── Accordion (Carbon: Advanced Configuration)
      └── AccordionItem
           ├── FormField: Unicode Normalization (Dropdown: NFC | NFKC | none)
           ├── FormField: Allow Overlapping (Toggle)
           └── FormField: Document Content Column (TextInput)
```

## Decisions & Alternatives

### Decision 1: Extend Shared `ListInput` with Optional Validation & Capacity Props
- **Rationale**: `ListInput` owns `inputValue` internally, trims/strips trailing commas inside `commit()`, and commits on `,` keypresses. An external wrapper cannot inspect raw uncommitted input for leading/trailing whitespace, prevent comma-splitting of phrases (e.g. `"Smith, Jr."`), or disable only the input + Add button at capacity while keeping row Remove buttons interactive. Extending `ListInput` with optional props (`validateItem`, `maxItems`, `maxItemsHelperText`, `trimOnCommit` defaulting to `true`, `commitOnComma` defaulting to `true`, `disabled`) solves all of these cleanly while keeping 100% backwards compatibility for all existing callers. When committing the `maxItems`-th item disables the input, `ListInput` moves focus to the first visible Remove button so keyboard users do not lose focus to `document.body`.
- **Alternatives Considered**:
  - *External wrapper around `ListInput`*: Infeasible because `ListInput` trims and clears `inputValue` before calling `onChange`.
  - *Dedicated `KeywordListInput` component*: Duplicates pagination, Carbon table markup, keyboard accessibility, and i18n strings already maintained in `ListInput`.

### Decision 2: Backend-Safe Mode Transitions (Never Nullify Booleans, Never Write Empty `lemmatizer_model`)
- **Rationale**: The backend validates strict types and cross-field constraints:
  - `case_sensitive` and `whole_word` must be `bool` (`None` raises `ValueError`).
  - In `stem` and `lemma` modes, `case_sensitive` must be `false` and `whole_word` must be `true`.
  - Outside `lemma` mode, `lemmatizer_model` must be `None`/omitted (`""` raises `ValueError`).
  - Therefore, when the user changes `match_mode`:
    - Switching **away from `lemma`** sets `lemmatizer_model` to `undefined` (omitted from serialized JSON, never `""`).
    - Switching **into `stem` or `lemma`** resets `case_sensitive` to `false` and `whole_word` to `true` (never `null`).
    - Switching **into `stem`** ensures `language` is populated with a supported Snowball language (default `'english'`).
    - Switching **into `literal`** restores `case_sensitive` (`false`) and `whole_word` (`true`) if not already valid booleans.
- **Alternatives Considered**: Nullifying hidden keys with `null` (rejected because `ElyraConverter` forwards `None` verbatim and `KeywordCountOperator` rejects `None` for booleans); retaining hidden fields untouched (rejected because `case_sensitive=true` or `whole_word=false` from `literal` mode fails validation in `stem`/`lemma` mode).

### Decision 3: Centralized Save-Button Gating via `saveValidation.ts`
- **Rationale**: `CommonPropertiesWrapper` calls `controller.setSaveButtonDisable(shouldDisableSave(...))` on every `propertyListener` event, and `CommonPropertiesPanel` calls `isReadOnly || shouldDisableSave(...)` on mount. Because `lemmatizer_model` and `doc_column` are marked `required: false` in backend metadata, direct `setSaveButtonDisable` calls from `KeywordCountPanelBody` would be overwritten by `CommonPropertiesWrapper` and could also accidentally re-enable Save in read-only mode (`appData.readOnly === true`). Following the `Chunker` pattern (`chunkSizeValidation.ts` + `saveValidation.ts`), a pure `keywordCountValidation.ts` module is registered under `OPERATOR_VALUE_VALIDATORS[NodeOperator.KEYWORD_COUNT]` and shared with `KeywordCountPanelBody` for inline error messages.
- **Alternatives Considered**: Calling `controller.setSaveButtonDisable` directly inside `KeywordCountPanelBody` (rejected due to race/overwrite with `CommonPropertiesWrapper` and read-only regression risk).

### Decision 4: Unicode Code-Point Counting, Normalization & Literal Casefold Parity
- **Rationale**: JavaScript `String.prototype.length` counts UTF-16 code units, not Unicode code points (e.g., astral symbols have `.length === 2` for 1 code point), and `toLowerCase()` / `trim()` differ slightly from Python's `str.casefold()` / `str.strip()`. `keywordCountValidation.ts`:
  - Counts code points via `[...str].length` and applies `str.normalize(form)` for `'NFC'`/`'NFKC'`.
  - Uses a `caseFold()` helper covering common full Unicode folds (e.g., `ß`/`ẞ` → `ss`, `İ`, `ς`, `µ`, `ſ`, Latin ligatures) for case-insensitive literal collision detection (such as `Straße` vs `STRASSE`) and post-casefold length re-checks against both the 50-code-point per-keyword and 1,000-code-point combined budgets.
  - Checks whitespace padding against Python's `str.strip()` whitespace class (`\p{White_Space}` plus `\u001C`–`\u001F`, `\u0085`).
  - **Accepted residual parity gap**: Full Unicode `CaseFolding.txt` coverage for rare scripts and linguistic stem/lemma canonicalization remain authoritative in backend flow validation, avoiding bundling large Unicode tables into the frontend.
- **Alternatives Considered**: Checking raw `.length` only (rejected because astral characters and `NFKC` compatibility expansions would disagree with backend validation).

### Decision 5: Identifier-Validated Text Input for spaCy Lemmatizer Model
- **Rationale**: The backend validates `lemmatizer_model` against `^[A-Za-z_][A-Za-z0-9_]*$` and installed `spacy_models` entry points without dynamic discovery or downloads. Using a `TextInput` with placeholder `en_core_web_sm`, client-side identifier validation, and an `InlineNotification` gives immediate feedback on malformed names (paths, URLs, dots, spaces) while allowing custom admin-installed model packages.
- **Alternatives Considered**: Static dropdown of common spaCy models (rejected because administrators can install custom pipelines or language packages).

## User Interactions & State Flow

| Interaction | UI Action | Controller / Validation Effect |
|---|---|---|
| Add keyword | Enter / click Add in `ListInput` | `validateItem` checks non-empty, no padding, ≤50 code points (raw & normalized), ≤1,000 combined code points (raw & normalized), and no duplicate/literal-mode collision; on pass, calls `controller.updatePropertyValue({ name: 'keywords' }, newKeywords)` |
| Remove keyword | Click delete on row | Calls `controller.updatePropertyValue({ name: 'keywords' }, filteredKeywords)` (works even when list was at max capacity 20) |
| Change Match Mode | Select dropdown item | Updates `match_mode`, clears `lemmatizer_model` to `undefined` when leaving `lemma`, resets `case_sensitive=false` and `whole_word=true` when entering `stem`/`lemma`, ensures `language='english'` when entering `stem`; `CommonPropertiesWrapper` re-evaluates `shouldDisableSave` |
| Toggle Case / Word | Toggle switch (literal mode) | Calls `controller.updatePropertyValue({ name: key }, checked)`; re-evaluates literal case-insensitive collisions on existing keywords |
| Edit Model | Type package name (lemma mode) | Calls `controller.updatePropertyValue({ name: 'lemmatizer_model' }, value)`; inline error + `saveValidation.ts` check non-empty and `^[A-Za-z_][A-Za-z0-9_]*$` |
| Change Normalization | Select `NFC`/`NFKC`/`none` | Calls `controller.updatePropertyValue({ name: 'unicode_normalization' }, value)`; re-evaluates normalized code-point limits and collisions on existing keywords |
| Edit Document Column | Type column name | Calls `controller.updatePropertyValue({ name: 'doc_column' }, value)`; inline error + `saveValidation.ts` block blank/whitespace-only values |
| Save Flyout | Click Flyout Save | Elyra calls `applyPropertyChanges`, committing node parameters to canvas DAG |

## Risks / Trade-offs

- **[Risk]** User enters a syntactically valid but uninstalled spaCy model in Lemma mode.
  - *Mitigation*: The input helper/tooltip and `InlineNotification` clearly state that models must be pre-installed by an administrator and note per-batch memory overhead. Backend flow validation reports a precise error if the package is missing.
- **[Risk]** User adds keywords that collide only after linguistic stemming or lemmatization (e.g. `run` vs `runs` in stem mode).
  - *Mitigation*: UI rejects exact duplicates (and case-insensitive/normalized duplicates in case-insensitive literal mode) immediately; backend flow validation handles stem/lemma collision checking.
- **[Risk]** User opens a flow JSON edited outside the UI with invalid `keyword_count` parameters (e.g., >20 keywords, padded keyword, or `case_sensitive: true` in stem mode).
  - *Mitigation*: Panel displays inline error state and `saveValidation.ts` keeps Save disabled without silently mutating node state on open.

## Migration Plan
- Standard client bundle release; backwards-compatible with all existing flow JSONs and all existing `ListInput` usages.
