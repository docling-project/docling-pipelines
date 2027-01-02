/**
 * @file LanguageDetect properties panel body.
 *
 * Renders the configuration UI for the `lang_detect` operator node.
 *
 * Parameters map directly to `LanguageDetect.get_metadata()["attributes"]`:
 *
 * **Data flow**:
 * - `useAppSelector(selectOperatorMetadata)` — backend attribute metadata (descriptions, defaults)
 * - `controller.getPropertyValue({ name })` — reads saved node parameter
 * - `controller.updatePropertyValue({ name }, value)` — writes node parameter on change
 */

import type React from 'react';
import { getRequiredParamValidator } from '@/utils/requiredParamValidation';
import { RequiredParamTooltip } from '@/components/common';
import { DefinitionTooltip, Dropdown, Toggle } from '@carbon/react';
import { useIntl } from 'react-intl';
import { useAppSelector } from '@/hooks';
import { selectOperatorMetadata } from '@/selectors';
import type { ElyraController, OperatorFeature } from '@/types';
import { NodeOperator } from '@/constants/operators';
import {
  LANGUAGE_DETECT_ATTR as ATTR,
  LANGUAGE_DETECT_PROVIDER_ITEMS as PROVIDER_ITEMS,
} from './constants';
import { messages } from './LanguageDetect.messages';
import { ReadOnlyFieldValue } from '../shared';
import { usePropertiesPanelReadOnly } from '../../PropertiesPanelContext';
import common from '../../CommonPropertiesPanel.module.scss';

interface LanguageDetectPanelBodyProps {
  controller: ElyraController;
}

export function LanguageDetectPanelBody({
  controller,
}: LanguageDetectPanelBodyProps): React.JSX.Element {
  const intl = useIntl();
  const { readOnly } = usePropertiesPanelReadOnly(controller);

  // ── Read operator attribute metadata from Redux ──
  const operatorMetadata = useAppSelector(selectOperatorMetadata);
  const nodeAttributes: Record<string, OperatorFeature> = operatorMetadata[NodeOperator.LANG_DETECT]?.attributes ?? {};

  // ── Read current saved values, falling back to backend defaults ──────────
  const languageProvider: string =
    (controller.getPropertyValue({ name: ATTR.LANGUAGE_PROVIDER }) as string | undefined)
    ?? (nodeAttributes[ATTR.LANGUAGE_PROVIDER]?.default as string | undefined)
    ?? 'fasttext';

  const filterUnknownLanguage: boolean =
    (controller.getPropertyValue({ name: ATTR.FILTER_UNKNOWN_LANGUAGE }) as boolean | undefined)
    ?? (nodeAttributes[ATTR.FILTER_UNKNOWN_LANGUAGE]?.default as boolean | undefined)
    ?? false;

  // ── Required param validation ─────────────────────────────────────────────
  const validate = getRequiredParamValidator(nodeAttributes);
  const languageProviderValidation = validate(ATTR.LANGUAGE_PROVIDER, languageProvider);

  return (
    <div className={common.commonPropertiesPanelBody}>

      {/* ── Language provider ────────────────────────────────────────── */}
      <div className={common.formField}>
        <div className={common.labelWithTooltip}>
          <RequiredParamTooltip
            paramId={ATTR.LANGUAGE_PROVIDER}
            nodeAttributes={nodeAttributes}
            definition={nodeAttributes[ATTR.LANGUAGE_PROVIDER]?.description ?? ''}
          >
            {intl.formatMessage(messages.languageProvider)}
          </RequiredParamTooltip>
        </div>
        {readOnly ? (
          <ReadOnlyFieldValue id="language_provider" value={languageProvider} />
        ) : (
          <Dropdown
            id="language_provider"
            titleText={intl.formatMessage(messages.languageProvider)}
            hideLabel
            label={intl.formatMessage(messages.selectProvider)}
            items={PROVIDER_ITEMS}
            selectedItem={languageProvider}
            onChange={({ selectedItem }: { selectedItem: string | null }) => {
              if (readOnly) { return; }
              if (selectedItem) {
                controller.updatePropertyValue({ name: ATTR.LANGUAGE_PROVIDER }, selectedItem);
              }
            }}
            invalid={languageProviderValidation.isInvalid}
            invalidText={languageProviderValidation.errorMessage}
          />
        )}
      </div>

      {/* ── Filter unknown language ──────────────────────────────────── */}
      <div className={common.formField}>
        <div className={common.labelWithTooltip}>
          <DefinitionTooltip
            definition={nodeAttributes[ATTR.FILTER_UNKNOWN_LANGUAGE]?.description ?? ''}
            openOnHover
            align="right"
          >
            {intl.formatMessage(messages.filterUnknownLanguage)}
          </DefinitionTooltip>
        </div>
        {readOnly ? (
          <ReadOnlyFieldValue
            id="filter_unknown_language"
            value={filterUnknownLanguage ? intl.formatMessage(messages.on) : intl.formatMessage(messages.off)}
          />
        ) : (
          <Toggle
            id="filter_unknown_language"
            labelText={intl.formatMessage(messages.filterUnknownLanguage)}
            hideLabel
            labelA={intl.formatMessage(messages.off)}
            labelB={intl.formatMessage(messages.on)}
            toggled={filterUnknownLanguage}
            onToggle={(checked: boolean) => {
              if (readOnly) { return; }
              controller.updatePropertyValue({ name: ATTR.FILTER_UNKNOWN_LANGUAGE }, checked);
            }}
          />
        )}
      </div>
    </div>
  );
}
