import { describe, it, expect } from 'vitest';
import {
  selectOperatorsState,
  selectOperatorMetadata,
  selectOperatorsLoading,
  selectOperatorsError,
  selectFeatureOptions,
  selectNodeFeatures,
  selectFeaturesLoading,
  selectNodeFeaturesForNode,
  selectOperatorCount,
  selectOperatorsByCategory,
} from '@/selectors/operatorsSelectors';
import type { RootState } from '@/store';
import { buildPreloadedState } from '../../mocks/fixtures/store.fixture';

function makeState(overrides: Partial<RootState['operators']> = {}): RootState {
  return buildPreloadedState({
    operators: {
      metadata: {},
      loading: false,
      error: null,
      featureOptions: {},
      nodeFeatures: {},
      featuresLoading: false,
      ...overrides,
    },
  }) as RootState;
}

describe('operatorsSelectors', () => {
  it('selectOperatorsState returns full slice state', () => {
    const state = makeState();
    expect(selectOperatorsState(state)).toEqual(state.operators);
  });

  it('selectOperatorMetadata returns metadata dict', () => {
    const meta = { chunker: { short_name: 'chunker' } as never };
    expect(selectOperatorMetadata(makeState({ metadata: meta }))).toEqual(meta);
  });

  it('selectOperatorsLoading returns loading flag', () => {
    expect(selectOperatorsLoading(makeState({ loading: true }))).toBe(true);
  });

  it('selectOperatorsError returns error string', () => {
    expect(selectOperatorsError(makeState({ error: 'oops' }))).toBe('oops');
  });

  it('selectFeatureOptions returns featureOptions', () => {
    const opts = { optA: ['1', '2'] };
    expect(selectFeatureOptions(makeState({ featureOptions: opts }))).toEqual(opts);
  });

  it('selectNodeFeatures returns nodeFeatures map', () => {
    const nodeFeatures = {
      'node-1': {
        input_features: {},
        output_features: {},
      },
    };
    expect(selectNodeFeatures(makeState({ nodeFeatures }))).toEqual(nodeFeatures);
  });

  it('selectFeaturesLoading returns featuresLoading flag', () => {
    expect(selectFeaturesLoading(makeState({ featuresLoading: true }))).toBe(true);
  });

  it('selectNodeFeaturesForNode returns features for existing node', () => {
    const nodeFeatures = {
      'node-1': {
        input_features: {},
        output_features: {},
      },
    };
    expect(selectNodeFeaturesForNode(makeState({ nodeFeatures }), 'node-1')).toEqual(
      nodeFeatures['node-1']
    );
  });

  it('selectNodeFeaturesForNode returns empty input/output features for unknown node', () => {
    expect(selectNodeFeaturesForNode(makeState(), 'unknown-node')).toEqual({
      input_features: {},
      output_features: {},
    });
  });

  it('selectNodeFeatures returns a stable frozen reference when nodeFeatures is missing', () => {
    const stateA = makeState({ nodeFeatures: undefined as never });
    const stateB = makeState({ nodeFeatures: undefined as never });
    const resultA = selectNodeFeatures(stateA);
    const resultB = selectNodeFeatures(stateB);

    expect(resultA).toBe(resultB);
    expect(Object.isFrozen(resultA)).toBe(true);
  });

  it('selectNodeFeaturesForNode returns a stable frozen reference when node is missing', () => {
    const state = makeState();
    const result1 = selectNodeFeaturesForNode(state, 'unknown-node-1');
    const result2 = selectNodeFeaturesForNode(state, 'unknown-node-2');

    expect(result1).toBe(result2);
    expect(result1.input_features).toBe(result2.input_features);
    expect(result1.output_features).toBe(result2.output_features);
    expect(Object.isFrozen(result1)).toBe(true);
    expect(Object.isFrozen(result1.input_features)).toBe(true);
  });

  it('selectOperatorCount counts metadata keys', () => {
    const meta = { a: {} as never, b: {} as never, c: {} as never };
    expect(selectOperatorCount(makeState({ metadata: meta }))).toBe(3);
  });

  it('selectOperatorsByCategory groups by category', () => {
    const meta = {
      chunker: { category: 'functional', short_name: 'chunker' } as never,
      embeddings: { category: 'functional', short_name: 'embeddings' } as never,
      extract: { category: 'extract', short_name: 'extract' } as never,
    };
    const grouped = selectOperatorsByCategory(makeState({ metadata: meta }));
    expect(grouped['functional']).toHaveLength(2);
    expect(grouped['extract']).toHaveLength(1);
  });
});
