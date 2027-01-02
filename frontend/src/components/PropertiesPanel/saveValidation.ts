/**
 * @file Save-button gating for the properties panel.
 *
 * Combines the generic required-parameter check with operator-specific value
 * validators. `CommonPropertiesWrapper` is the single caller: it evaluates this
 * on controller init, on every property change, and when the operator metadata
 * or loading state changes.
 */

import { NodeOperator } from '@/constants/operators';
import { hasAnyRequiredParamMissing } from '@/utils/requiredParamValidation';
import type { OperatorFeature } from '@/types';
import { hasInvalidChunkSize } from './CustomPanels/Chunker/chunkSizeValidation';
import { hasInvalidKeywordCountConfig } from './CustomPanels/KeywordCount/keywordCountValidation';

type OperatorValueValidator = (propertyValues: Record<string, unknown>) => boolean;

/** Per-operator validators returning true when the current values are invalid. */
const OPERATOR_VALUE_VALIDATORS: Partial<Record<string, OperatorValueValidator>> = {
  [NodeOperator.CHUNKER]: hasInvalidChunkSize,
  [NodeOperator.KEYWORD_COUNT]: hasInvalidKeywordCountConfig,
};

/**
 * True when Save must be disabled: a required param is missing, or the
 * operator-specific validator reports an invalid value.
 */
export function shouldDisableSave(
  operatorName: string,
  nodeAttributes: Record<string, OperatorFeature>,
  propertyValues: Record<string, unknown>
): boolean {
  if (hasAnyRequiredParamMissing(nodeAttributes, propertyValues)) {
    return true;
  }
  return OPERATOR_VALUE_VALIDATORS[operatorName]?.(propertyValues) ?? false;
}
