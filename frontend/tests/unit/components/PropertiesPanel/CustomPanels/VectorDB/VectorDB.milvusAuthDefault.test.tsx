import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent } from '@testing-library/react';
import { renderWithProviders } from '../../../../../utils/renderWithProviders';
import { VectorDBPanelBody } from '@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDB';

type SaveData = {
  resourceName: string;
  similarityMetric: string;
  engine: string;
  featureMappings: unknown[];
  addSparseVector: boolean;
};

// Capture the tearsheet's onSave so the feature-mapping save handler can be driven
// directly without opening the tearsheet (which would trigger enrichment API calls).
let capturedOnSave: ((data: SaveData) => void) | undefined;

vi.mock('@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDBFeatureMappingTearsheet', () => ({
  VectorDBFeatureMappingTearsheet: (props: { onSave: (data: SaveData) => void }) => {
    capturedOnSave = props.onSave;
    return null;
  },
}));

const SAVE_DATA: SaveData = {
  resourceName: 'my_collection',
  similarityMetric: 'L2',
  engine: '',
  featureMappings: [{ feature_name: 'content', mapped_column_name: 'text' }],
  addSparseVector: false,
};

const makeController = (provider: string, providerConfig?: Record<string, unknown>) => ({
  getAppData: vi.fn(() => ({
    operatorMetadata: {},
    nodeId: 'node-1',
    pipelineFlow: { pipelines: [{ nodes: [] }] },
    nodeFeatureMap: {},
  })),
  getPropertyValue: vi.fn((p: { name: string }) => {
    if (p.name === 'provider') return provider;
    if (p.name === 'provider_config' && providerConfig !== undefined) return JSON.stringify(providerConfig);
    return undefined;
  }),
  updatePropertyValue: vi.fn(),
  setSaveButtonDisable: vi.fn(),
  getPipelineFlow: vi.fn(() => ({ pipelines: [{ nodes: [] }] })),
});

const providerConfigWrites = (controller: ReturnType<typeof makeController>): Record<string, unknown>[] =>
  (controller.updatePropertyValue as ReturnType<typeof vi.fn>).mock.calls
    .filter((c: unknown[]) => (c[0] as { name: string }).name === 'provider_config')
    .map((c: unknown[]) => c[1] as Record<string, unknown>);

const lastProviderConfigWrite = (controller: ReturnType<typeof makeController>): Record<string, unknown> => {
  const writes = providerConfigWrites(controller);
  expect(writes.length).toBeGreaterThan(0);
  return writes[writes.length - 1] as Record<string, unknown>;
};

describe('VectorDB panel - Milvus auth_type default persistence', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedOnSave = undefined;
  });

  describe('default standalone authentication without user interaction', () => {
    it('displays standalone in the dropdown when auth_type is not saved', () => {
      renderWithProviders(<VectorDBPanelBody controller={makeController('milvus', {})} />);
      expect(document.getElementById('milvus-auth-type')?.textContent).toContain('standalone');
    });

    it('does not write to the controller on mount (flow is not marked modified)', () => {
      const controller = makeController('milvus', {});
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      expect(controller.updatePropertyValue).not.toHaveBeenCalled();
    });

    it('does not write to the controller on mount for an explicitly configured auth_type', () => {
      const controller = makeController('milvus', { auth_type: 'token', token: 't' });
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      expect(controller.updatePropertyValue).not.toHaveBeenCalled();
    });
  });

  describe('connection configuration updates', () => {
    it.each([
      ['milvus-host', 'host', 'milvus.example.com', 'milvus.example.com'],
      ['milvus-port', 'port', '19531', 19531],
      ['milvus-database', 'database', 'analytics', 'analytics'],
    ])('persists auth_type=standalone when %s is edited', (id, key, input, expected) => {
      const controller = makeController('milvus', {});
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      fireEvent.change(document.getElementById(id) as HTMLInputElement, { target: { value: input } });
      const written = lastProviderConfigWrite(controller);
      expect(written[key]).toBe(expected);
      expect(written.auth_type).toBe('standalone');
    });

    it('persists auth_type=standalone when the Secure toggle is changed', () => {
      const controller = makeController('milvus', {});
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      fireEvent.click(document.getElementById('milvus-secure') as HTMLElement);
      const written = lastProviderConfigWrite(controller);
      expect(written.secure).toBe(true);
      expect(written.auth_type).toBe('standalone');
    });

    it('persists auth_type=standalone alongside credential edits', () => {
      const controller = makeController('milvus', {});
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      fireEvent.change(document.getElementById('milvus-username') as HTMLInputElement, {
        target: { value: 'root' },
      });
      expect(lastProviderConfigWrite(controller).auth_type).toBe('standalone');
    });
  });

  describe('feature-mapping save without an explicitly selected auth type', () => {
    it('persists auth_type=standalone together with the resource name and similarity', () => {
      const controller = makeController('milvus', { host: 'localhost' });
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      expect(capturedOnSave).toBeDefined();
      act(() => { capturedOnSave?.(SAVE_DATA); });
      const written = lastProviderConfigWrite(controller);
      expect(written).toMatchObject({
        host: 'localhost',
        auth_type: 'standalone',
        collection_name: 'my_collection',
        metric_type: 'L2',
      });
    });

    it('persists auth_type=standalone when provider_config was never written', () => {
      const controller = makeController('milvus');
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      act(() => { capturedOnSave?.(SAVE_DATA); });
      expect(lastProviderConfigWrite(controller).auth_type).toBe('standalone');
    });
  });

  describe('preservation of existing authentication types', () => {
    it.each(['grpc', 'uri', 'token', 'lite'])('keeps auth_type=%s on connection edits', (authType) => {
      const controller = makeController('milvus', { auth_type: authType, uri: './milvus.db', host: 'h' });
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      fireEvent.change(document.getElementById('milvus-database') as HTMLInputElement, {
        target: { value: 'analytics' },
      });
      expect(lastProviderConfigWrite(controller).auth_type).toBe(authType);
    });

    it.each(['grpc', 'uri', 'token', 'lite'])('keeps auth_type=%s on feature-mapping save', (authType) => {
      const controller = makeController('milvus', { auth_type: authType, uri: './milvus.db', host: 'h' });
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      act(() => { capturedOnSave?.(SAVE_DATA); });
      expect(lastProviderConfigWrite(controller).auth_type).toBe(authType);
    });
  });

  describe('OpenSearch configuration behaviour is unchanged', () => {
    it('does not add auth_type when OpenSearch connection fields are edited', () => {
      const controller = makeController('opensearch', {});
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      fireEvent.change(document.getElementById('opensearch-host') as HTMLInputElement, {
        target: { value: 'os.example.com' },
      });
      const written = lastProviderConfigWrite(controller);
      expect(written).toEqual({ host: 'os.example.com' });
    });

    it('does not add auth_type on OpenSearch feature-mapping save', () => {
      const controller = makeController('opensearch', { host: 'localhost' });
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      act(() => { capturedOnSave?.({ ...SAVE_DATA, engine: 'faiss', similarityMetric: 'l2' }); });
      expect(lastProviderConfigWrite(controller)).not.toHaveProperty('auth_type');
    });

    it('does not write to the controller on mount', () => {
      const controller = makeController('opensearch', {});
      renderWithProviders(<VectorDBPanelBody controller={controller} />);
      expect(controller.updatePropertyValue).not.toHaveBeenCalled();
    });
  });
});
