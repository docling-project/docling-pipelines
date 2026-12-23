import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import { renderWithProviders } from '../../../../../utils/renderWithProviders';
import { VectorDBFeatureMappingTearsheet } from '@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDBFeatureMappingTearsheet';
import { getProviderConfig } from '@/components/PropertiesPanel/CustomPanels/VectorDB/constants';
import { enrichFlowFeaturesForNode } from '@/components/PropertiesPanel/CustomPanels/VectorDB/vectordb-enrichment';
import type { VectorDBEnrichmentResult } from '@/types';

vi.mock(
  '@/components/PropertiesPanel/CustomPanels/VectorDB/vectordb-enrichment',
  () => ({ enrichFlowFeaturesForNode: vi.fn().mockResolvedValue(null) })
);

vi.mock('@carbon/ibm-products', () => ({
  Tearsheet: ({
    open,
    children,
    onClose,
    actions,
  }: {
    open: boolean;
    children: React.ReactNode;
    onClose: () => void;
    actions?: Array<{ label: string; onClick: () => void; disabled?: boolean }>;
  }) =>
    open ? (
      <div data-testid="tearsheet">
        <div data-testid="tearsheet-body">{children}</div>
        {actions?.map((a) => (
          <button key={a.label} onClick={a.onClick} disabled={a.disabled}>
            {a.label}
          </button>
        ))}
        <button onClick={onClose}>Close</button>
      </div>
    ) : null,
  ErrorEmptyState: ({ title, subtitle }: { title: string; subtitle: string }) => (
    <div data-testid="error-empty-state">
      <span>{title}</span>
      <span>{subtitle}</span>
    </div>
  ),
}));

const mockEnrich = vi.mocked(enrichFlowFeaturesForNode);

const baseProps = {
  open: true,
  onClose: vi.fn(),
  onSave: vi.fn(),
  providerCfg: getProviderConfig('singlestore'),
  provider: 'singlestore',
  savedResourceName: '',
  currentFeatureMappings: [],
  pipelineFlow: { pipelines: [{ nodes: [] }] },
  nodeId: 'node-1',
  parsedProviderConfig: { database: 'docs' },
  addSparseVector: false,
  vectorSimilarityOptions: ['dot_product', 'euclidean_distance'],
  savedVectorSimilarity: 'dot_product',
  engineOptions: [] as string[],
  savedEngine: '',
};

const feature = (name: string, mandatory = false) => ({
  name,
  type: 'string',
  description: name,
  available_for_filter: false,
  available_for_vector_db: true,
  mandatory_for_vector_db: mandatory,
  node_id: 'node-1',
  tags: [] as string[],
});

const result = (overrides: Partial<VectorDBEnrichmentResult> = {}): VectorDBEnrichmentResult => ({
  available_resources: ['chunks'],
  selected_resource_schema: {},
  feature_mappings: [{ feature_name: 'content', mapped_column_name: 'text' }],
  is_docpipe_supported_resource: { supported: true },
  stored_resource_metadata: { vector_similarity: null, dimension_size: null, index_type: null },
  available_features: { content: feature('content', true) },
  ...overrides,
});

const waitForControls = async (): Promise<void> => {
  await waitFor(() => { expect(document.getElementById('resource-select')).toBeInTheDocument(); });
};

describe('VectorDBFeatureMappingTearsheet - SingleStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockEnrich.mockResolvedValue(result());
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('describes the resource as a table and uses the SingleStore example as the placeholder', async () => {
    renderWithProviders(<VectorDBFeatureMappingTearsheet {...baseProps} />);
    await waitForControls();

    expect(screen.getByText(/search or select a table name/i)).toBeInTheDocument();
    expect(document.getElementById('new-resource-name')).toHaveAttribute('placeholder', 'e.g. docpipe_chunks');
  });

  it('offers the two distance metrics with their SQL names', async () => {
    renderWithProviders(<VectorDBFeatureMappingTearsheet {...baseProps} />);
    await waitForControls();

    const dropdown = document.getElementById('similarity-metric-select') as HTMLElement;
    expect(dropdown).toHaveTextContent('DOT_PRODUCT');
    fireEvent.click(screen.getByRole('combobox', { name: /distance metric/i }));

    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
      'DOT_PRODUCT',
      'EUCLIDEAN_DISTANCE',
    ]);
  });

  it('saves the selected new-table metric as the lower-case option value', async () => {
    renderWithProviders(<VectorDBFeatureMappingTearsheet {...baseProps} />);
    await waitForControls();
    fireEvent.change(document.getElementById('new-resource-name') as HTMLElement, { target: { value: 'chunks_v2' } });
    fireEvent.click(screen.getByRole('combobox', { name: /distance metric/i }));
    fireEvent.click(screen.getByRole('option', { name: 'EUCLIDEAN_DISTANCE' }));

    fireEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(baseProps.onSave).toHaveBeenCalledWith(
      expect.objectContaining({ resourceName: 'chunks_v2', similarityMetric: 'euclidean_distance' })
    );
  });

  it('shows the stored upper-case metric of an existing table read-only and does not show an index type', async () => {
    mockEnrich.mockResolvedValue(
      result({
        stored_resource_metadata: { vector_similarity: 'DOT_PRODUCT', dimension_size: 768, index_type: 'hnsw_flat' },
      })
    );
    renderWithProviders(<VectorDBFeatureMappingTearsheet {...baseProps} savedResourceName="chunks" />);
    await waitForControls();

    expect(document.getElementById('similarity-metric-readonly')).toHaveValue('DOT_PRODUCT');
    expect(document.getElementById('similarity-metric-readonly')).toBeDisabled();
    expect(document.getElementById('dimension-size-readonly')).toHaveValue('768');
    expect(document.getElementById('index-type-readonly')).toBeNull();
    expect(document.getElementById('index-type-select')).toBeNull();
  });

  it('shows the full-text toggle with BM25 wording', async () => {
    renderWithProviders(<VectorDBFeatureMappingTearsheet {...baseProps} />);
    await waitForControls();

    expect(screen.getByRole('checkbox', { name: /sparse \(bm25\) keyword retrieval/i })).toBeInTheDocument();
  });

  it('rejects a table name longer than 64 characters and one that is not an identifier', async () => {
    renderWithProviders(<VectorDBFeatureMappingTearsheet {...baseProps} />);
    await waitForControls();

    for (const name of ['x'.repeat(65), '1chunks', 'my-table']) {
      fireEvent.change(document.getElementById('new-resource-name') as HTMLElement, { target: { value: name } });
      expect(screen.getByRole('button', { name: /^save$/i })).toBeDisabled();
    }
    fireEvent.change(document.getElementById('new-resource-name') as HTMLElement, { target: { value: 'x'.repeat(64) } });
    expect(screen.getByRole('button', { name: /^save$/i })).not.toBeDisabled();
  });
});
