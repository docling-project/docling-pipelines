import { describe, it, expect } from 'vitest';
import { buildVectorDBEnrichmentFlow, extractVectorDBNodeResult } from '@/components/PropertiesPanel/CustomPanels/VectorDB';

describe('vectordb-enrichment', () => {
  describe('buildVectorDBEnrichmentFlow', () => {
    const makePipelineFlow = () => ({
      pipelines: [
        {
          nodes: [
            { id: 'node-1', parameters: { provider: 'opensearch', provider_config: '{"host":"localhost"}' } },
            { id: 'node-2', parameters: { provider: 'milvus', provider_config: {} } },
          ],
        },
      ],
    });

    it('returns a patched flow object', () => {
      const result = buildVectorDBEnrichmentFlow(makePipelineFlow(), 'node-1', 'opensearch', { host: 'localhost' }, 'index_name');
      expect(result).toHaveProperty('pipelines');
    });

    it('normalises provider_config from string to object on each node', () => {
      const result = buildVectorDBEnrichmentFlow(makePipelineFlow(), 'node-1', 'opensearch', { host: 'localhost' }, 'index_name') as any;
      // node-1's provider_config was a string '{"host":"localhost"}' — after patching it becomes an object
      const node = result.pipelines[0].nodes[0];
      expect(typeof node.parameters.provider_config).toBe('object');
    });

    it('sends the supplied current mappings instead of the pipeline snapshot mappings', () => {
      const savedMappings = [{ feature_name: 'content', mapped_column_name: 'text' }];
      const currentMappings = [{ feature_name: 'name', mapped_column_name: 'text' }];
      const parameters = { provider_config: { collection_name: 'Docs' }, feature_mappings: savedMappings };
      const flow = { pipelines: [{ nodes: [{ id: 'node-1', parameters }] }] };

      const patched = buildVectorDBEnrichmentFlow(
        flow, 'node-1', 'weaviate', { host: 'db' }, 'collection_name', 'Docs', true, currentMappings
      );

      expect(patched).toMatchObject({
        pipelines: [{ nodes: [{ parameters: { feature_mappings: currentMappings, add_sparse_vector: true } }] }],
      });
      expect(parameters.feature_mappings).toEqual(savedMappings);
    });

    it('clears snapshot mappings when the caller requests fresh mappings', () => {
      const flow = { pipelines: [{ nodes: [{ id: 'node-1', parameters: {
        feature_mappings: [{ feature_name: 'name', mapped_column_name: 'text' }],
      } }] }] };
      const patched = buildVectorDBEnrichmentFlow(
        flow, 'node-1', 'weaviate', { host: 'db' }, 'collection_name', 'Other', true
      );
      expect(patched).toHaveProperty('pipelines.0.nodes.0.parameters.feature_mappings', []);
    });

    it('does not mutate the original flow', () => {
      const original = makePipelineFlow();
      buildVectorDBEnrichmentFlow(original, 'node-1', 'opensearch', { host: 'h' }, 'index_name');
      expect(original.pipelines[0]?.nodes[0]?.parameters.provider_config).toBe('{"host":"localhost"}');
    });
  });

  describe('extractVectorDBNodeResult', () => {
    it('returns null when response has no pipelines', () => {
      const result = extractVectorDBNodeResult({} as any, 'node-1');
      expect(result).toBeNull();
    });

    it('returns null when nodeId is not found', () => {
      const response = { pipelines: [{ nodes: [{ id: 'other-node', parameters: {} }] }] };
      const result = extractVectorDBNodeResult(response as any, 'node-1');
      expect(result).toBeNull();
    });

    it('returns null when node exists but available_resources is not an array', () => {
      // extractVectorDBNodeResult only returns non-null when available_resources is present
      const response = {
        pipelines: [{ nodes: [{ id: 'node-1', parameters: { enriched_data: true } }] }],
      };
      const result = extractVectorDBNodeResult(response as any, 'node-1');
      expect(result).toBeNull();
    });

    it('returns VectorDBEnrichmentResult when node has available_resources array', () => {
      const response = {
        pipelines: [{
          nodes: [{
            id: 'node-1',
            parameters: {
              available_resources: ['idx-1'],
              feature_mappings: [],
              available_features: {},
              selected_resource_schema: {},
              is_docpipe_supported_resource: {},
              stored_resource_metadata: { vector_similarity: null, dimension_size: null },
            },
          }],
        }],
      };
      const result = extractVectorDBNodeResult(response as any, 'node-1');
      expect(result).not.toBeNull();
      expect(result?.available_resources).toEqual(['idx-1']);
    });

    describe('stored_resource_metadata.index_type', () => {
      const buildResponse = (stored: unknown) => ({
        pipelines: [{
          nodes: [{
            id: 'node-1',
            parameters: {
              available_resources: ['idx-1'],
              feature_mappings: [],
              available_features: {},
              selected_resource_schema: {},
              is_docpipe_supported_resource: {},
              stored_resource_metadata: stored,
            },
          }],
        }],
      });

      it('passes through a stored index_type', () => {
        const result = extractVectorDBNodeResult(
          buildResponse({ vector_similarity: 'L2', dimension_size: 4, index_type: 'IVF_FLAT' }) as any,
          'node-1'
        );
        expect(result?.stored_resource_metadata?.index_type).toBe('IVF_FLAT');
        expect(result?.stored_resource_metadata?.vector_similarity).toBe('L2');
      });

      it('defaults index_type to null when absent', () => {
        const result = extractVectorDBNodeResult(
          buildResponse({ vector_similarity: null, dimension_size: null }) as any,
          'node-1'
        );
        expect(result?.stored_resource_metadata?.index_type).toBeNull();
      });

      it('keeps index_type null when explicitly null', () => {
        const result = extractVectorDBNodeResult(
          buildResponse({ vector_similarity: null, dimension_size: null, index_type: null }) as any,
          'node-1'
        );
        expect(result?.stored_resource_metadata?.index_type).toBeNull();
      });

      it('tolerates stored_resource_metadata being null', () => {
        const result = extractVectorDBNodeResult(buildResponse(null) as any, 'node-1');
        expect(result?.stored_resource_metadata?.index_type).toBeNull();
      });
    });
  });
});
