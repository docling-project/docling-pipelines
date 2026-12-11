/**
 * @fileoverview Selectors for accessing operators state from Redux store.
 * Provides both basic and memoized selectors for efficient state access.
 */

// TODO: Update with API implementation
import { createSelector } from '@reduxjs/toolkit';
import type { RootState } from '@/store';
import type { NodeFeatureEntry, OperatorMetadata } from '@/types';

// Basic selectors

/** Selects the entire operators state slice */
export const selectOperatorsState = (state: RootState): RootState['operators'] => state.operators;

/** Selects the operator metadata dictionary */
export const selectOperatorMetadata = (state: RootState): RootState['operators']['metadata'] => state.operators.metadata;

/** Selects the loading state for operators operations */
export const selectOperatorsLoading = (state: RootState): RootState['operators']['loading'] => state.operators.loading;

/** Selects the error message for operators operations */
export const selectOperatorsError = (state: RootState): string | null => state.operators.error;

/** Selects the feature options configuration */
export const selectFeatureOptions = (state: RootState): RootState['operators']['featureOptions'] => state.operators.featureOptions;

/** Selects the enriched node features map */
export const selectNodeFeatures = (state: RootState): Record<string, NodeFeatureEntry> => state.operators.nodeFeatures ?? {};

/** Selects loading state for feature enrichment API calls */
export const selectFeaturesLoading = (state: RootState): boolean => state.operators.featuresLoading ?? false;

/**
 * Returns the input_features and output_features for a specific node ID.
 * Each feature entry has: name, type, description, node_id (source node), tags, etc.
 */
export const selectNodeFeaturesForNode = (state: RootState, nodeId: string): NodeFeatureEntry =>
  state.operators.nodeFeatures?.[nodeId] ?? { input_features: {}, output_features: {} };

// Memoized selectors for derived state

/**
 * Groups operators by their category.
 * Operators without a category are placed in 'uncategorized'.
 * @returns Dictionary mapping category names to arrays of operators
 * @example
 * {
 *   'extract': [{ key: 'extract_op', category: 'extract', ... }],
 *   'ingest': [{ key: 'ingest_op', category: 'ingest', ... }]
 * }
 */
export const selectOperatorsByCategory = createSelector(
  [selectOperatorMetadata],
  (metadata) => {
    const byCategory: Record<string, Array<OperatorMetadata & { key: string }>> = {};
    Object.entries(metadata).forEach(([key, operator]) => {
      const category = operator.category ?? 'uncategorized';
      byCategory[category] ??= [];
      byCategory[category].push({ key, ...operator });
    });
    return byCategory;
  }
);

/**
 * Counts the total number of operators in metadata.
 * @returns The number of operators
 */
export const selectOperatorCount = createSelector(
  [selectOperatorMetadata],
  (metadata) => Object.keys(metadata).length
);
