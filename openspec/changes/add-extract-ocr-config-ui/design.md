# Design

## Context

See `proposal.md` for motivation. Backend behavior that drives the UX decisions below:

- **Block shape.** `ocr` is `{enabled, engine, mode, engine_options}` and is identical for both providers. Operator metadata supplies the descriptions, the engine and mode `valid_values`, and the defaults.
- **Partial and empty blocks.** A non-empty `ocr` block is a usable OCR block, even when partial: the backend fills in the missing keys with its defaults. `null`, absent and `{}` are not usable, and `docling_serve` then falls back to its legacy fields.
- **VLM replaces OCR.** For both providers, OCR settings are ignored while `vlm_pipeline` is set, including an empty `{}` object (`null` and absent mean no VLM).
- **Legacy `docling_serve` fields.** `do_ocr` (default on), `ocr_engine` (free text) and `ocr_languages` apply only when there is no usable OCR block. `ocr_engine` may hold any string, but the `ocr` block only accepts the engine `valid_values`.
- **`engine_options`.** Keys depend on the engine. `docling_serve` honors only `lang`. For `docling_library`, a key the selected engine does not support makes OCR fall back to defaults with only a log warning, and nothing rejects it beforehand.

## Decisions

### D1. One shared, metadata-driven OCR section

The Extract panel renders one OCR section for either provider. It is props-driven (the effective block, the metadata `ocr` node and one `onChange`), has no provider branching, and reuses Carbon `Toggle` and `Dropdown`, `DefinitionTooltip` and `JsonTextArea`. It contains no provider-specific configuration or persistence logic; provider-specific helper text is passed in as props. It follows the properties panel's existing read-only conventions, like the other Extract controls, and defines no read-only behavior of its own.

Tooltips (`description`), dropdown items (`valid_values`, raw strings) and defaults all come from the metadata, which is used when configuration values are absent. There are no hardcoded engine or mode lists. If the active provider's metadata has no `ocr` schema, the section is not rendered, and there is no separate degraded state. A defensive fallback value is added only where a concrete need exists, following how the panel already falls back for other metadata defaults. Labels and helper text stay in `Extract.messages.ts`.

### D2. Persistence through the panel's controller refs

Every OCR edit calls one panel-level function that persists `{ ...textExtractionRef.current, provider_config: next }` with a single `update(ATTR.TEXT_EXTRACTION, ...)`, like the existing toggles. `updateTextProviderConfig` sets one key, so it cannot set `ocr` and remove the legacy keys (D4) in one update. A new pure helper only computes the next `provider_config` (no React, no writes), so the persisted shape is unit testable.

When a usable OCR block exists, an edit changes only the edited key. When there is none, the new block is built from the effective settings the section displays plus the user's edit, so settings the user did not modify keep their effective behavior. For example, a legacy `do_ocr: false` becomes `enabled: false`, not the default `true`. Other `provider_config` keys are preserved, and clearing `engine_options` removes the key.

### D3. VLM gating applies to both providers

The OCR section is hidden while `provider_config.vlm_pipeline` is configured, for either provider, because OCR settings have no effect then. "Configured" means not null or absent, so an empty `{}` object counts for both providers. This does not depend on the panel having a VLM control: the serve panel has none, but a saved serve flow can still contain `vlm_pipeline`. The stored `ocr` block is not modified. The library VLM toggle's description gains a sentence stating that it replaces OCR.

### D4. Legacy `docling_serve` fields

A usable OCR block takes precedence: the section shows and edits it, and the legacy keys are neither read nor modified. `docling_library` has no legacy fields.

When there is no usable OCR block, on `docling_serve` only:

- **Display (no write).** `enabled` comes from `do_ocr` (boolean, else the metadata default), `engine_options.lang` from `ocr_languages` (when a non-empty list), and `engine` from `ocr_engine`. The dependent controls follow the toggle as usual, so with `do_ocr: false` only the toggle is visible and turning it on migrates with the legacy-derived engine and options:
  - **unset** (falsy: absent, `null` or empty string): the metadata default engine is shown selected, with no warning;
  - **supported** (one of `valid_values`): that engine is shown selected;
  - **unsupported** (see below): no engine is selected.
- **Migration (first edit only).** The block is built from the displayed values plus the edit, so unmodified settings keep their effective behavior, and in the same update `do_ocr`, `ocr_engine` and `ocr_languages` are removed.
- **Unsupported legacy engine.** A legacy engine outside `valid_values` cannot be stored in the `ocr` block, and creating the block makes the legacy fields stop applying, so the first OCR edit replaces the engine the user configured. "Unsupported" means truthy and not in `valid_values`. The truthy check is intentional and mirrors the backend, which uses any truthy `ocr_engine` as the engine, including a whitespace-only or non-string value, and ignores falsy ones. Such a value is a configured engine, so it is not shown as the default: the engine dropdown is left unselected and a warning notification states that the metadata default engine will be used if no supported engine is selected. The notification uses the panel's existing Carbon `InlineNotification` warning pattern (as in `Embeddings` and `DocumentClassifier`), not a field-level validation error, and does not depend on the toggle, since turning it on is also a migrating edit. OCR controls keep their usual behavior. If the user changes an OCR setting without choosing an engine, the migration uses the metadata default engine and the notification stays, with a message stating that the default engine has been applied, so the automatic change is noticeable. Explicitly selecting a supported engine removes it. After migration the node no longer has the unsupported legacy value, so this "applied" state is local to the OCR section and is not persisted. It needs no reset logic: Save, Cancel and node switches already unmount the section, and keying it by provider covers provider switches, so it never carries over. Opening the node or editing other Extract properties never migrates.

### D5. `engine_options` is a plain JSON editor

`engine_options` uses `JsonTextArea` and persists only valid JSON objects. Changing the engine keeps it, so the user's input is not discarded silently. The helper text states that the keys depend on the engine, advises reviewing them when changing the engine, and notes that `docling_serve` only uses `lang`.

## Risks / Trade-offs

- **An OCR edit on an unsupported legacy engine replaces it with the metadata default.** The notification states this beforehand and again after it happens. A user who wants to keep a server-specific preset can leave the OCR settings untouched.
- **Retained `engine_options` can be incompatible with a newly selected engine.** On `docling_library`, OCR then silently falls back to defaults. The UI does not validate keys per engine and only advises reviewing them in the helper text. Accepted because the editor is free-form by design.
