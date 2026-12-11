/**
 * @fileoverview Redux slice for managing operators state.
 * Handles operator metadata, feature options, and configuration data.
 */

import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type { NodeFeatureEntry, OperatorsState, OperatorMetadata } from '@/types';

const initialState: OperatorsState = {
  metadata: {},
  featureOptions: {},
  nodeFeatures: {},
  loading: false,
  featuresLoading: false,
  error: null,
};

/**
 * Redux slice for operators state management.
 * Manages operator metadata and available feature options.
 */
const operatorsSlice = createSlice({
  name: 'operators',
  initialState,
  reducers: {
    // ── Operator metadata fetch lifecycle ──────────────────────────────────
    /**
     * Sets the complete operators metadata map.
     * Clears loading and error states on success.
     * @param state - Current operators state
     * @param action - Action containing the metadata map
     */
    setOperatorMetadata: (state, action: PayloadAction<Record<string, OperatorMetadata>>) => {
      state.metadata = action.payload;
      state.loading = false;
      state.error = null;
    },
    /**
     * Sets the loading state for operator metadata fetch operations.
     * @param state - Current operators state
     * @param action - Action containing the loading boolean
     */
    setLoading: (state, action: PayloadAction<boolean>) => {
      state.loading = action.payload;
    },
    /**
     * Sets an error and clears loading state for operator metadata fetch.
     * @param state - Current operators state
     * @param action - Action containing the error or null
     */
    setError: (state, action: PayloadAction<string | null>) => {
      state.error = action.payload;
      state.loading = false;
    },
    /**
     * Clears the current operator metadata error.
     * @param state - Current operators state
     */
    clearError: (state) => {
      state.error = null;
    },

    // ── Feature options and enriched node features ─────────────────────────
    /**
     * Sets the available feature options for operator configuration.
     * @param state - Current operators state
     * @param action - Action containing the feature options map
     */
    setFeatureOptions: (state, action: PayloadAction<Record<string, unknown>>) => {
      state.featureOptions = action.payload;
    },
    /**
     * Stores enriched feature metadata keyed by node ID.
     * Each entry contains input_features and output_features for that node.
     * @param state - Current operators state
     * @param action - Action containing the full enriched pipeline flow (backend response)
     */
    setNodeFeatures: (state, action: PayloadAction<Record<string, NodeFeatureEntry>>) => {
      state.nodeFeatures = action.payload;
    },
    /**
     * Sets loading state specifically for feature enrichment API calls.
     * @param state - Current operators state
     * @param action - Action containing the loading boolean
     */
    setFeaturesLoading: (state, action: PayloadAction<boolean>) => {
      state.featuresLoading = action.payload;
    },
  },
});

export const {
  setOperatorMetadata,
  setFeatureOptions,
  setNodeFeatures,
  setFeaturesLoading,
  setLoading,
  setError,
  clearError,
} = operatorsSlice.actions;

export default operatorsSlice.reducer;
