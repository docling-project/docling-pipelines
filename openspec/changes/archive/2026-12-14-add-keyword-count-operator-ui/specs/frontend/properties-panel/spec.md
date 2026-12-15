# Spec Delta

## ADDED Requirements

### Requirement: Keyword Count operator configuration panel
The properties panel SHALL provide a custom configuration body for the `keyword_count` operator that renders keyword entry, matching strategy controls, and advanced normalization settings. Opening an existing node with pre-existing invalid parameters SHALL display inline error feedback and disable Save without silently mutating the node's saved properties on open.

#### Scenario: Keyword count operator node selected
- **WHEN** the user selects a `keyword_count` node on the canvas and opens the properties flyout
- **THEN** the panel renders the `ListInput` for `keywords`, the `match_mode` dropdown, mode-dependent controls, and the advanced options accordion (`unicode_normalization`, `allow_overlapping`, `doc_column`)

#### Scenario: Initial configuration loaded from canvas node
- **WHEN** an existing `keyword_count` node with saved properties is opened
- **THEN** the panel populates the keyword list, selected matching mode, and active parameters from the node's saved property values

#### Scenario: Pre-existing invalid node configuration opened
- **WHEN** an existing `keyword_count` node loaded from flow JSON contains an invalid configuration (such as more than 20 keywords, a whitespace-padded keyword, or a malformed `lemmatizer_model`)
- **THEN** the panel displays inline validation feedback without silently mutating the stored parameters on open
- **AND** the flyout Save button remains disabled until the user resolves the invalid values

---

### Requirement: Keyword Count match mode field gating
The Keyword Count panel SHALL dynamically adapt visible fields based on `match_mode` (`literal`, `stem`, `lemma`) and SHALL apply backend-safe parameter transitions on mode changes: clearing `lemmatizer_model` to `undefined` (never `""`) when leaving `lemma`, resetting `case_sensitive` to `false` and `whole_word` to `true` (never `null`) when entering `stem` or `lemma`, and ensuring `language` is set to a valid Snowball language (default `english`) when entering `stem`.

#### Scenario: Literal mode renders case-sensitivity and whole-word toggles
- **WHEN** `match_mode` is set to `literal`
- **THEN** the panel renders `case_sensitive` (default: `false`) and `whole_word` (default: `true`) toggles
- **AND** `language` and `lemmatizer_model` fields are hidden

#### Scenario: Stem mode renders Snowball language selector
- **WHEN** `match_mode` is set to `stem`
- **THEN** the panel renders a `language` dropdown listing the 15 supported Snowball languages (`arabic`, `danish`, `dutch`, `english`, `finnish`, `french`, `german`, `hungarian`, `italian`, `norwegian`, `portuguese`, `romanian`, `russian`, `spanish`, `swedish`; default: `english`)
- **AND** `case_sensitive`, `whole_word`, and `lemmatizer_model` fields are hidden

#### Scenario: Lemma mode renders lemmatizer model input and operational note
- **WHEN** `match_mode` is set to `lemma`
- **THEN** the panel renders a required `lemmatizer_model` text input and an inline informational notice explaining that the spaCy model package must be pre-installed and noting micro-batching memory overhead
- **AND** `language`, `case_sensitive`, and `whole_word` fields are hidden

#### Scenario: Switching from lemma to literal clears lemmatizer model safely
- **WHEN** the user switches `match_mode` from `lemma` to `literal`
- **THEN** `lemmatizer_model` is cleared to `undefined` (not `""`) in the parameter state
- **AND** `case_sensitive` (`false`) and `whole_word` (`true`) toggles are displayed with valid boolean values

#### Scenario: Switching from literal to stem or lemma resets literal-only booleans
- **WHEN** the user has `match_mode` set to `literal` with `case_sensitive: true` and `whole_word: false`, and switches `match_mode` to `stem` or `lemma`
- **THEN** `case_sensitive` is reset to `false` and `whole_word` is reset to `true` (not `null`)
- **AND** when switching to `stem`, `language` is set to `'english'` if not already a valid Snowball language

---

### Requirement: Keyword list boundary validation
The panel SHALL enforce 1–20 keywords, at most 50 Unicode code points per keyword and 1,000 combined code points (before and after selected Unicode normalization), no empty or whitespace-padded items, literal comma preservation, exact duplicate rejection in all modes, and case-insensitive/normalized duplicate rejection in case-insensitive `literal` mode.

#### Scenario: Whitespace padding rejected
- **WHEN** the user attempts to add a keyword with leading or trailing whitespace (such as `" contract"`)
- **THEN** the input displays an inline validation error without trimming or committing the value

#### Scenario: Keyword length limit enforced in Unicode code points
- **WHEN** the user attempts to add a keyword exceeding 50 Unicode code points (before or after the selected Unicode normalization)
- **THEN** the input displays an inline validation error indicating the 50-character limit and does not commit the value

#### Scenario: Combined code-point budget enforced
- **WHEN** adding a keyword or changing `unicode_normalization` causes the combined normalized length of keywords to exceed 1,000 Unicode code points
- **THEN** adding the keyword is rejected with an inline validation error (or an inline list error is shown if caused by a normalization change) and Save is disabled

#### Scenario: Duplicate and literal case-insensitive collisions rejected
- **WHEN** the user attempts to commit an exact duplicate keyword, or commits a keyword that collides case-insensitively/after normalization while `match_mode` is `literal` and `case_sensitive` is `false` (such as `"contract"` when `"Contract"` is already listed)
- **THEN** the input displays an inline validation error and does not commit the value

#### Scenario: Toggling case-sensitivity flags existing collisions
- **WHEN** `match_mode` is `literal` with `case_sensitive: true` and keywords `["Contract", "contract"]`, and the user toggles `case_sensitive` to `false`
- **THEN** the panel displays an inline error identifying the collision and disables Save until resolved

#### Scenario: Comma inside a keyword phrase is preserved
- **WHEN** the user types `"Smith, Jr."` and commits via Enter or the Add button
- **THEN** the single keyword `"Smith, Jr."` is added intact rather than splitting on the comma

#### Scenario: Total keyword capacity reached
- **WHEN** the keyword list contains 20 committed entries
- **THEN** the keyword text input and Add button are disabled with helper text indicating the 20-keyword capacity limit
- **AND** the Remove buttons on committed rows remain enabled so the user can delete entries

---

### Requirement: Keyword Count save readiness gating
Save readiness for `keyword_count` SHALL be registered in shared `saveValidation.ts` (`OPERATOR_VALUE_VALIDATORS`) and SHALL disable Save whenever `keywords` is empty or invalid, `match_mode` is `lemma` with a blank or non-identifier `lemmatizer_model` (`^[A-Za-z_][A-Za-z0-9_]*$`), `doc_column` is blank, or the panel is read-only.

#### Scenario: Empty keyword list blocks saving
- **WHEN** a `keyword_count` node has zero committed keywords
- **THEN** the flyout Save button is disabled

#### Scenario: Missing or malformed lemmatizer model in lemma mode blocks saving
- **WHEN** `match_mode` is `lemma` and `lemmatizer_model` is empty, whitespace-only, or fails `^[A-Za-z_][A-Za-z0-9_]*$` (such as `./models/en` or `https://example.com/model`)
- **THEN** the panel marks the model field invalid with an explanatory message and disables the flyout Save button

#### Scenario: Blank document column blocks saving
- **WHEN** `doc_column` is cleared to an empty or whitespace-only string
- **THEN** the panel marks the document column field invalid and disables the flyout Save button

#### Scenario: Valid configuration enables saving in edit mode
- **WHEN** the panel is in edit mode, at least 1 valid keyword is committed without collisions, `doc_column` is non-blank, and all mode-specific constraints are satisfied
- **THEN** the flyout Save button is enabled

#### Scenario: Read-only mode keeps controls and Save disabled
- **WHEN** a `keyword_count` node with a valid configuration is opened with `readOnly: true`
- **THEN** the configuration controls are disabled and the flyout Save button remains disabled

---

### Requirement: Keyword Count accessibility and localization
Every control in the Keyword Count panel SHALL be keyboard-operable, expose an accessible label, programmatically associate inline validation messages with its control, and resolve all user-visible labels, option names, tooltips, notices, and validation errors from `KeywordCount.messages.ts` (using `src.components.PropertiesPanel.CustomPanels.KeywordCount.*` message IDs with ICU placeholders extracted to `frontend/src/i18n/messages_en.json`).

#### Scenario: Accessible labels and invalid states
- **WHEN** the Keyword Count panel renders in valid, invalid, or read-only states
- **THEN** every input, dropdown, toggle, and button has an accessible name and any invalid field exposes its validation message via Carbon `invalid`/`invalidText`

#### Scenario: Localized strings via message catalogue
- **WHEN** the Keyword Count panel renders
- **THEN** all labels, helper texts, dropdown option labels, notices, and error messages come from `KeywordCount.messages.ts` via `intl.formatMessage` and exist in `frontend/src/i18n/messages_en.json`
