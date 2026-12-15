import { describe, it, expect } from 'vitest';
import {
  ConfigurationPanelState,
  METADATA_INDEPENDENT_OPERATORS,
  getConfigurationPanelState,
} from '@/components/PropertiesPanel/panelState';
import { NodeOperator } from '@/constants/operators';

describe('panelState', () => {
  describe('METADATA_INDEPENDENT_OPERATORS', () => {
    it('contains branching, merge, ededup, and doc_quality', () => {
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.BRANCHING)).toBe(true);
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.MERGING)).toBe(true);
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.DEDUPLICATION)).toBe(true);
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.DOC_QUALITY)).toBe(true);
    });

    it('does not contain operators that depend on metadata', () => {
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.INGEST_SOURCE)).toBe(false);
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.CHUNKER)).toBe(false);
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.EMBEDDINGS)).toBe(false);
      expect(METADATA_INDEPENDENT_OPERATORS.has(NodeOperator.EXTRACT)).toBe(false);
    });
  });

  describe('getConfigurationPanelState', () => {
    it('returns PLACEHOLDER when hasRegisteredPanel is false', () => {
      const state = getConfigurationPanelState({
        hasRegisteredPanel: false,
        isMetadataIndependent: false,
        hasPopulatedAttributes: false,
        isLoading: false,
      });
      expect(state).toBe(ConfigurationPanelState.PLACEHOLDER);
    });

    it('returns METADATA_INDEPENDENT when isMetadataIndependent is true even if loading or empty', () => {
      const stateWhileLoading = getConfigurationPanelState({
        hasRegisteredPanel: true,
        isMetadataIndependent: true,
        hasPopulatedAttributes: false,
        isLoading: true,
      });
      expect(stateWhileLoading).toBe(ConfigurationPanelState.METADATA_INDEPENDENT);

      const stateWhenError = getConfigurationPanelState({
        hasRegisteredPanel: true,
        isMetadataIndependent: true,
        hasPopulatedAttributes: false,
        isLoading: false,
      });
      expect(stateWhenError).toBe(ConfigurationPanelState.METADATA_INDEPENDENT);
    });

    it('returns FORM when hasPopulatedAttributes is true', () => {
      const state = getConfigurationPanelState({
        hasRegisteredPanel: true,
        isMetadataIndependent: false,
        hasPopulatedAttributes: true,
        isLoading: false,
      });
      expect(state).toBe(ConfigurationPanelState.FORM);
    });

    it('returns FORM when hasPopulatedAttributes is true even if isLoading is true', () => {
      const state = getConfigurationPanelState({
        hasRegisteredPanel: true,
        isMetadataIndependent: false,
        hasPopulatedAttributes: true,
        isLoading: true,
      });
      expect(state).toBe(ConfigurationPanelState.FORM);
    });

    it('returns LOADING when hasPopulatedAttributes is false and isLoading is true', () => {
      const state = getConfigurationPanelState({
        hasRegisteredPanel: true,
        isMetadataIndependent: false,
        hasPopulatedAttributes: false,
        isLoading: true,
      });
      expect(state).toBe(ConfigurationPanelState.LOADING);
    });

    it('returns ERROR when hasPopulatedAttributes is false and isLoading is false', () => {
      const state = getConfigurationPanelState({
        hasRegisteredPanel: true,
        isMetadataIndependent: false,
        hasPopulatedAttributes: false,
        isLoading: false,
      });
      expect(state).toBe(ConfigurationPanelState.ERROR);
    });
  });
});
