/**
 * @file Noop properties panel body.
 *
 * Renders the configuration UI for the `noop` operator node.
 *
 *
 * **Data flow**:
 * - Field value is read from `controller.getPropertyValue()` (saved node params),
 *   falling back to the operator metadata default when available, then to the
 *   frontend constant default.
 * - Changes are written back immediately via `controller.updatePropertyValue()`.
 */

import type React from 'react';
import { getRequiredParamValidator } from '@/utils/requiredParamValidation';
import { RequiredParamTooltip } from '@/components/common';
import { NumberInput } from '@carbon/react';
import { useIntl } from 'react-intl';
import { useAppSelector } from '@/hooks';
import { selectOperatorMetadata } from '@/selectors';
import type { ElyraController, OperatorFeature } from '@/types';
import { NodeOperator } from '@/constants/operators';
import { NOOP_ATTRIBUTE as ATTR, NOOP_DEFAULTS } from './constants';
import { messages } from './Noop.messages';
import { ReadOnlyFieldValue } from '../shared';
import { usePropertiesPanelReadOnly } from '../../PropertiesPanelContext';
import common from '../../CommonPropertiesPanel.module.scss';

interface NoopPanelBodyProps {
  controller: ElyraController;
}

export function NoopPanelBody({ controller }: NoopPanelBodyProps): React.JSX.Element {
  const intl = useIntl();
  const { readOnly } = usePropertiesPanelReadOnly(controller);
  // ── Read operator attribute metadata from Redux ──
  const operatorMetadata = useAppSelector(selectOperatorMetadata);
  const nodeAttributes: Record<string, OperatorFeature> = operatorMetadata[NodeOperator.NOOP]?.attributes ?? {};

  // ── Read current saved value, falling back to backend default then frontend default ──
  const sleepSec: number =
    (controller.getPropertyValue({ name: ATTR.SLEEP_SEC }) as number | undefined) ??
    (nodeAttributes[ATTR.SLEEP_SEC]?.default as number | undefined) ??
    NOOP_DEFAULTS.SLEEP_SEC;

  // ── Required param validation ─────────────────────────────────────────────
  const validate = getRequiredParamValidator(nodeAttributes);
  const sleepSecValidation = validate(ATTR.SLEEP_SEC, sleepSec);

  return (
    <div className={common.commonPropertiesPanelBody}>

      {/* ── Sleep duration ────────────────────────────────────────────── */}
      <div className={common.formField}>
        <div className={common.labelWithTooltip}>
          <RequiredParamTooltip
            paramId={ATTR.SLEEP_SEC}
            nodeAttributes={nodeAttributes}
            definition={
              (nodeAttributes[ATTR.SLEEP_SEC]?.description as string | undefined) ??
              intl.formatMessage(messages.sleepSecDescription)
            }
          >
            {intl.formatMessage(messages.sleepSec)}
          </RequiredParamTooltip>
        </div>
        {readOnly ? (
          <ReadOnlyFieldValue id="sleep_sec" value={sleepSec} />
        ) : (
          <NumberInput
            id="sleep_sec"
            label={intl.formatMessage(messages.sleepSec)}
            hideLabel
            value={sleepSec}
            min={0}
            step={1}
            onChange={(_e: unknown, { value }: { value: number | string }) => {
              if (readOnly) { return; }
              const parsedNumInput = Number(value);
              if (!Number.isNaN(parsedNumInput)) {
                controller.updatePropertyValue({ name: ATTR.SLEEP_SEC }, parsedNumInput);
              }
            }}
            invalid={sleepSecValidation.isInvalid}
            invalidText={sleepSecValidation.errorMessage}
          />
        )}
      </div>

    </div>
  );
}
