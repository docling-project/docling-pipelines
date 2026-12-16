import { NodeOperator } from '@/constants/operators';

/**
 * Enumeration of possible display states for the Configuration tab in the properties panel.
 */
export enum ConfigurationPanelState {
  /** The selected node has no registered configuration panel component */
  PLACEHOLDER = 'placeholder',

  /** The operator belongs to the metadata-independent set and renders immediately */
  METADATA_INDEPENDENT = 'metadata_independent',

  /** Operator metadata is populated with attributes; the custom configuration form renders */
  FORM = 'form',

  /** Operator metadata request is in flight */
  LOADING = 'loading',

  /** Operator metadata request failed or returned no attributes for the operator */
  ERROR = 'error',
}

/**
 * Set of operators whose configuration panel does not depend on operator metadata.
 * Panels in this set render immediately without waiting for operator metadata.
 *
 * NOTE: A panel that reads operator metadata must NOT be added to this set.
 */
export const METADATA_INDEPENDENT_OPERATORS: ReadonlySet<string> = new Set([
  NodeOperator.BRANCHING,
  NodeOperator.MERGING,
  NodeOperator.DEDUPLICATION,
  NodeOperator.DOC_QUALITY,
]);

/**
 * Set of known operators that have a registered custom configuration panel.
 */
export const REGISTERED_OPERATORS: ReadonlySet<string> = new Set(Object.values(NodeOperator));

/**
 * Returns whether an operator has a registered configuration panel.
 */
export function isRegisteredOperator(operatorName: string): boolean {
  return REGISTERED_OPERATORS.has(operatorName);
}

export interface GetPanelStateParams {
  operatorName: string;
  hasPopulatedAttributes: boolean;
  isLoading: boolean;
}

/**
 * Derives the Configuration tab panel state independently of UI components.
 *
 * Evaluation priority:
 * 1. If no panel is registered for the operator -> PLACEHOLDER
 * 2. If the operator belongs to METADATA_INDEPENDENT_OPERATORS -> METADATA_INDEPENDENT
 * 3. If operator metadata is populated with attributes -> FORM
 * 4. If metadata is loading -> LOADING
 * 5. Otherwise (failed or empty/unpopulated metadata) -> ERROR
 */
export function getConfigurationPanelState({
  operatorName,
  hasPopulatedAttributes,
  isLoading,
}: GetPanelStateParams): ConfigurationPanelState {
  if (!isRegisteredOperator(operatorName)) {
    return ConfigurationPanelState.PLACEHOLDER;
  }
  if (METADATA_INDEPENDENT_OPERATORS.has(operatorName)) {
    return ConfigurationPanelState.METADATA_INDEPENDENT;
  }
  if (hasPopulatedAttributes) {
    return ConfigurationPanelState.FORM;
  }
  if (isLoading) {
    return ConfigurationPanelState.LOADING;
  }
  return ConfigurationPanelState.ERROR;
}
