import { describe, it, expect } from 'vitest';
import {
  getProviderConfig,
  DEFAULT_ALGORITHM_VALUES,
  VECTORDB_PROVIDERS,
  DEFAULT_INDEX_TYPE_VALUES,
} from '@/components/PropertiesPanel/CustomPanels/VectorDB/constants';

describe('getProviderConfig index algorithm fields', () => {
  it('maps OpenSearch to the algorithm key', () => {
    const cfg = getProviderConfig('opensearch');
    expect(cfg.indexTypeKey).toBe('algorithm');
    expect(cfg.indexTypeLabel).toBe('Algorithm');
    expect(cfg.defaultIndexType).toBe('hnsw');
    expect(cfg.defaultIndexTypeValues).toEqual(DEFAULT_ALGORITHM_VALUES);
    expect(cfg.resourceSpecificKeys).toContain('algorithm');
  });

  it('maps Milvus to the index_type key', () => {
    const cfg = getProviderConfig('milvus');
    expect(cfg.indexTypeKey).toBe('index_type');
    expect(cfg.indexTypeLabel).toBe('Index type');
    expect(cfg.defaultIndexType).toBe('HNSW');
    expect(cfg.defaultIndexTypeValues).toEqual(DEFAULT_INDEX_TYPE_VALUES);
    expect(cfg.resourceSpecificKeys).toContain('index_type');
  });

  it('keeps the Milvus fallback list free of removed sparse index types', () => {
    expect(DEFAULT_INDEX_TYPE_VALUES).not.toContain('SPARSE_INVERTED_INDEX');
    expect(DEFAULT_INDEX_TYPE_VALUES).not.toContain('SPARSE_WAND');
    expect(DEFAULT_INDEX_TYPE_VALUES).toHaveLength(13);
  });

  it('falls back to the OpenSearch config for unknown providers', () => {
    expect(getProviderConfig('unknown').indexTypeKey).toBe('algorithm');
  });
});

describe('getProviderConfig', () => {
  it('returns the Weaviate entry, not the OpenSearch fallback', () => {
    const cfg = getProviderConfig('weaviate');
    expect(cfg).toBe(getProviderConfig(VECTORDB_PROVIDERS.WEAVIATE));
    expect(cfg).not.toBe(getProviderConfig('opensearch'));
    expect(cfg.resourceNameKey).toBe('collection_name');
    expect(cfg.similarityKey).toBe('distance_metric');
    expect(cfg.hasEngine).toBe(false);
    expect(cfg.defaultSimilarityValues).toEqual(['cosine', 'dot', 'l2-squared', 'manhattan', 'hamming']);
    expect(cfg.supportsSparse).toBe(true);
    expect(cfg.sparseLabel).toBe('bm25');
    expect(cfg.advancedOnlyKeys).toEqual(['index_type', 'index_parameters']);
    expect(cfg.resourceNameExample).toBe('DocumentChunks');
  });

  it('falls back to OpenSearch for an unknown provider', () => {
    expect(getProviderConfig('unknown')).toBe(getProviderConfig('opensearch'));
  });

  it('keeps the Advanced-only keys out of the managed connection keys of every provider', () => {
    for (const provider of Object.values(VECTORDB_PROVIDERS)) {
      const cfg = getProviderConfig(provider);
      for (const key of cfg.advancedOnlyKeys) {
        expect(cfg.connectionKeys).not.toContain(key);
        expect(cfg.resourceSpecificKeys).toContain(key);
      }
    }
  });
});
