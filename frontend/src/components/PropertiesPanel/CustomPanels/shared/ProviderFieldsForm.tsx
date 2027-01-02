/**
 * @file ProviderFieldsForm
 *
 * Renders a structured per-field form driven by the provider schema embedded
 * in the `provider_config.providers[provider]` entry of the operator metadata.
 *
 * Each field in the provider's `properties` map is rendered as the appropriate
 * Carbon input based on its `type` value:
 *
 *   string (sensitive) → VaultInput (supports plaintext or vault:// URI)
 *   string (non-sensitive) → TextInput
 *   int64 / double (nullable)  → NullableNumberInput (toggle + number input)
 *   int64 / double (required)  → NumberInput
 *   boolean → Toggle
 *   list → ListInput  (Add button + table; string[] stored as array)
 *   json → JsonTextArea  (raw JSON object)
 *
 * Sensitivity is determined by `keyInfo.sensitive === true` from operator metadata.
 * Nullability is determined by `keyInfo.default === null` from operator metadata.
 *
 * No wiring occurs here.
 * The component calls `onChange(fieldKey, value)` so the parent can
 * decide which controller attribute(s) to write to once.
 */

import { useEffect, useState, type ChangeEvent, type JSX } from 'react';
import {
  NumberInput,
  TextInput,
  Toggle,
} from '@carbon/react';
import { DefinitionTooltip } from '@carbon/react';
import { useIntl } from 'react-intl';
import { JsonTextArea, ListInput, VaultInput } from '@/components/common';
import { ReadOnlyFieldValue } from './ReadOnlyFieldValue';
import type { OperatorFeature } from '@/types';
import common from '../../CommonPropertiesPanel.module.scss';
import { messages } from './ProviderFieldsForm.messages';
import { buildRangeText, isOutOfRange } from './rangeValidation';

// ── Hidden fields ─────────────────────────────────────────────────────────────
// Fields that are intentionally suppressed from the provider form because they
// are already covered by a dedicated top-level operator attribute.
const HIDDEN_FIELDS = new Set([
  'file_extensions',
]);

// ── Types ─────────────────────────────────────────────────────────────────────

export interface ProviderFieldsFormProps {
  /** Property definitions from `provider_config.providers[provider].properties`. */
  properties: Record<string, OperatorFeature>;
  /** Current field values keyed by property key. */
  values: Record<string, unknown>;
  /**
   * Called when the user changes a field.
   * Parent component decides how to persist the value.
   */
  onChange: (fieldKey: string, value: unknown) => void;
  /** When true, all rendered provider fields display as read-only label + value pairs. */
  readOnly?: boolean;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function asString(v: unknown): string {
  if (v === undefined || v === null) {return '';}
  return String(v);
}

function asNumber(v: unknown): number | string {
  if (v === undefined || v === null) {return '';}
  const n = Number(v);
  return Number.isFinite(n) ? n : '';
}

function asBoolean(v: unknown, defaultValue = false): boolean {
  if (typeof v === 'boolean') {return v;}
  return defaultValue;
}

function asStringArray(v: unknown): string[] {
  if (Array.isArray(v)) {return v.map(String);}
  if (typeof v === 'string' && v.trim()) {
    return v.split(',').map((s) => s.trim()).filter(Boolean);
  }
  return [];
}

// ── NullableNumberInput ───────────────────────────────────────────────────────
// Used for int64/double fields whose backend type is `int | None`.
// A toggle controls whether the field is set (on) or null/no-limit (off).

interface NullableNumberInputProps {
  id: string;
  label: string;
  value: number | null | undefined;
  minValue?: number;
  maxValue?: number;
  onChange: (value: number | null) => void;
}

function NullableNumberInput({
  id,
  label,
  value,
  minValue,
  maxValue,
  onChange,
}: NullableNumberInputProps): JSX.Element {
  const intl = useIntl();
  const isEnabled = value !== null && value !== undefined;
  const [draft, setDraft] = useState<number | string>(isEnabled ? value : '');

  useEffect(() => {
    setDraft(isEnabled ? value : '');
  }, [isEnabled, value]);

  const outOfRange = isOutOfRange(draft, minValue, maxValue);

  const rangeText = buildRangeText(intl, minValue, maxValue);

  function handleToggle(checked: boolean): void {
    if (checked) {
      const initial = minValue ?? 1;
      setDraft(initial);
      onChange(initial);
    } else {
      setDraft('');
      onChange(null);
    }
  }

  function handleNumberChange(_e: unknown, { value: v }: { value: number | string }): void {
    setDraft(v);
    if (v === '' || v === undefined) {
      onChange(null);
      return;
    }
    const n = Number(v);
    if (Number.isFinite(n)) {
      onChange(n);
    }
  }

  return (
    <div className={common.nullableNumberInputWrapper}>
      <Toggle
        id={`${id}-toggle`}
        labelA={intl.formatMessage(messages.noLimit)}
        labelB={intl.formatMessage(messages.setLimit)}
        toggled={isEnabled}
        onToggle={handleToggle}
      />
      {isEnabled && (
        <NumberInput
          id={id}
          label={label}
          hideLabel
          value={draft}
          min={minValue}
          max={maxValue}
          helperText={!outOfRange ? rangeText : undefined}
          invalid={outOfRange}
          invalidText={outOfRange ? rangeText : undefined}
          onChange={handleNumberChange}
        />
      )}
    </div>
  );
}

// ── ProviderFieldsForm ────────────────────────────────────────────────────────

/**
 * Renders one Carbon input per property defined in the provider schema.
 * Ordering follows the natural order of the `properties` object.
 */
export function ProviderFieldsForm({
  properties,
  values,
  onChange,
  readOnly = false,
}: ProviderFieldsFormProps): JSX.Element {
  const intl = useIntl();
  // In read-only mode, `useProviderConfigDefaults` skips seeding defaults into
  // the controller so opening a panel never mutates state. Fall back to schema
  // defaults for display when no provider_config values have been persisted yet.
  const effectiveValues: Record<string, unknown> =
    readOnly && Object.keys(values).length === 0
      ? Object.fromEntries(
          Object.entries(properties)
            .filter(([, def]) => def.default !== undefined)
            .map(([key, def]) => [key, def.default])
        )
      : values;
  const handleFieldChange = (fieldKey: string, value: unknown): void => {
    if (readOnly) {
      return;
    }
    onChange(fieldKey, value);
  };
  return (
    <>
      {Object.entries(properties).map(([fieldKey, keyInfo]: [string, OperatorFeature]) => {
        if (HIDDEN_FIELDS.has(fieldKey)) {return null;}
        const label = keyInfo.name ?? fieldKey;
        const description = keyInfo.description ?? '';
        const isRequired = keyInfo.required === true;
        const labelText = isRequired ? intl.formatMessage(messages.requiredLabel, { name: label }) : label;
        const inputId = `provider-field-${fieldKey}`;

        // VaultInput owns its own header row.
        const isSensitive = keyInfo.type === 'string' && keyInfo.sensitive === true;

        if (isSensitive) {
          return (
            <div key={fieldKey} className={common.formField}>
              <VaultInput
                id={inputId}
                labelText={labelText}
                labelComponent={
                  <DefinitionTooltip
                    definition={description}
                    openOnHover
                    align="right"
                  >
                    {labelText}
                  </DefinitionTooltip>
                }
                value={asString(effectiveValues[fieldKey])}
                readOnly={readOnly}
                onChange={(v: string) => { handleFieldChange(fieldKey, v); }}
              />
            </div>
          );
        }

        const isNumeric = keyInfo.type === 'int64' || keyInfo.type === 'double';
        const isNullable = isNumeric && keyInfo.default === null;
        const currentNum = asNumber(effectiveValues[fieldKey]);
        const numOutOfRange = currentNum !== '' && isOutOfRange(currentNum, keyInfo.min_value, keyInfo.max_value);
        const numRangeText = buildRangeText(intl, keyInfo.min_value, keyInfo.max_value);

        return (
          <div key={fieldKey} className={common.formField}>
            <div className={common.labelWithTooltip}>
              <DefinitionTooltip
                definition={description}
                openOnHover
                align="right"
              >
                {labelText}
              </DefinitionTooltip>
            </div>

            {/* boolean → Toggle (or On/Off text in readOnly) */}
            {keyInfo.type === 'boolean' && (
              readOnly ? (
                <ReadOnlyFieldValue
                  id={inputId}
                  value={
                    asBoolean(effectiveValues[fieldKey], keyInfo.default as boolean | undefined ?? false)
                      ? intl.formatMessage(messages.on)
                      : intl.formatMessage(messages.off)
                  }
                />
              ) : (
                <Toggle
                  id={inputId}
                  labelText={label}
                  hideLabel
                  labelA={intl.formatMessage(messages.off)}
                  labelB={intl.formatMessage(messages.on)}
                  toggled={asBoolean(values[fieldKey], keyInfo.default as boolean | undefined ?? false)}
                  onToggle={(checked: boolean) => { handleFieldChange(fieldKey, checked); }}
                />
              )
            )}

            {/* int64 / double, nullable (default: null) → NullableNumberInput (or value / No limit in readOnly) */}
            {isNullable && (
              readOnly ? (
                <ReadOnlyFieldValue
                  id={inputId}
                  value={
                    effectiveValues[fieldKey] !== null && effectiveValues[fieldKey] !== undefined
                      ? Number(effectiveValues[fieldKey])
                      : intl.formatMessage(messages.noLimit)
                  }
                />
              ) : (
                <NullableNumberInput
                  id={inputId}
                  label={label}
                  value={values[fieldKey] as number | null | undefined}
                  minValue={keyInfo.min_value}
                  maxValue={keyInfo.max_value}
                  onChange={(v) => { handleFieldChange(fieldKey, v); }}
                />
              )
            )}

            {/* int64 / double, non-null default → NumberInput (or value in readOnly) */}
            {isNumeric && !isNullable && (
              readOnly ? (
                <ReadOnlyFieldValue
                  id={inputId}
                  value={currentNum !== '' ? currentNum : (keyInfo.default as number | undefined)}
                />
              ) : (
                <NumberInput
                  id={inputId}
                  label={label}
                  hideLabel
                  value={currentNum !== '' ? currentNum : keyInfo.default as number | undefined}
                  min={keyInfo.min_value}
                  max={keyInfo.max_value}
                  helperText={!numOutOfRange ? numRangeText : undefined}
                  invalid={numOutOfRange}
                  invalidText={numOutOfRange ? numRangeText : undefined}
                  onChange={(_e: unknown, { value }: { value: number | string }) => {
                    handleFieldChange(fieldKey, value === '' ? undefined : Number(value));
                  }}
                />
              )
            )}

            {/* list → ListInput (read-only paginated table in readOnly) */}
            {keyInfo.type === 'list' && (
              <ListInput
                id={inputId}
                labelText={label}
                tableTitle={`Added ${label.toLowerCase()}`}
                items={asStringArray(effectiveValues[fieldKey])}
                placeholder={`Enter ${label.toLowerCase()}`}
                helperText="Type a value and press Enter, comma, or click Add to add it."
                readOnly={readOnly}
                onChange={(items: string[]) => { handleFieldChange(fieldKey, items); }}
              />
            )}

            {/* json → JsonTextArea (formatted code block in readOnly) */}
            {keyInfo.type === 'json' && (
              <JsonTextArea
                id={inputId}
                labelText={label}
                rows={3}
                readOnly={readOnly}
                storedValue={typeof effectiveValues[fieldKey] === 'object' && effectiveValues[fieldKey] !== null
                  ? effectiveValues[fieldKey] as Record<string, unknown>
                  : null}
                onChange={(value) => { handleFieldChange(fieldKey, value ?? undefined); }}
              />
            )}

            {/* string non-sensitive → TextInput (or plain text in readOnly) */}
            {keyInfo.type === 'string' && keyInfo.sensitive !== true && (
              readOnly ? (
                <ReadOnlyFieldValue id={inputId} value={asString(effectiveValues[fieldKey])} />
              ) : (
                <TextInput
                  id={inputId}
                  labelText={label}
                  hideLabel
                  value={asString(effectiveValues[fieldKey])}
                  onChange={(e: ChangeEvent<HTMLInputElement>) => {
                    handleFieldChange(fieldKey, e.target.value);
                  }}
                />
              )
            )}
          </div>
        );
      })}
    </>
  );
}
