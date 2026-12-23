import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import { renderWithProviders } from '../../../../../utils/renderWithProviders';
import { VectorDBPanelBody } from '@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDB';
import { enrichFlowFeaturesForNode } from '@/components/PropertiesPanel/CustomPanels/VectorDB/vectordb-enrichment';
import { getProviderConfig } from '@/components/PropertiesPanel/CustomPanels/VectorDB/constants';

vi.mock(
  '@/components/PropertiesPanel/CustomPanels/VectorDB/vectordb-enrichment',
  () => ({ enrichFlowFeaturesForNode: vi.fn().mockResolvedValue(null) })
);

// The tearsheet is replaced by a marker so "opened" is observable without Carbon's portal.
vi.mock('@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDBFeatureMappingTearsheet', () => ({
  VectorDBFeatureMappingTearsheet: ({
    open,
    parsedProviderConfig,
  }: {
    open: boolean;
    parsedProviderConfig: Record<string, unknown>;
  }) =>
    open ? <div data-testid="tearsheet">{JSON.stringify(parsedProviderConfig)}</div> : null,
}));

const PROVIDERS_METADATA = {
  vectordb: {
    attributes: {
      provider: { default: 'opensearch' },
      provider_config: {
        providers: {
          opensearch: { properties: {} },
          milvus: { properties: {} },
          weaviate: { properties: {} },
          singlestore: { properties: {} },
        },
      },
    },
  },
};

interface PanelState {
  provider?: string;
  providerConfig?: Record<string, unknown> | string;
  featureMappings?: unknown[];
}

const makeController = ({
  provider = 'singlestore',
  providerConfig = {},
  featureMappings = [],
}: PanelState = {}) => ({
  getAppData: vi.fn(() => ({
    nodeId: 'node-1',
    pipelineFlow: { pipelines: [{ nodes: [] }] },
    nodeFeatureMap: {},
  })),
  getPropertyValue: vi.fn((p: { name: string }) => {
    if (p.name === 'provider') return provider;
    if (p.name === 'provider_config') return providerConfig;
    if (p.name === 'feature_mappings') return featureMappings;
    return undefined;
  }),
  updatePropertyValue: vi.fn(),
  setSaveButtonDisable: vi.fn(),
  getPipelineFlow: vi.fn(() => ({ pipelines: [{ nodes: [] }] })),
});

const configWrites = (controller: ReturnType<typeof makeController>): Array<Record<string, unknown>> =>
  controller.updatePropertyValue.mock.calls
    .filter(([target]) => (target as { name: string }).name === 'provider_config')
    .map(([, value]) => value as Record<string, unknown>);

const clickAddFeatureMappings = (): void => {
  fireEvent.click(screen.getByRole('button', { name: /add feature mappings/i }));
};

const selectOption = (dropdownName: RegExp, optionName: string): void => {
  fireEvent.click(screen.getByRole('combobox', { name: dropdownName }));
  fireEvent.click(screen.getByRole('option', { name: optionName }));
};

const renderPanel = (ui: React.ReactElement) =>
  renderWithProviders(ui, {
    preloadedState: {
      operators: {
        metadata: PROVIDERS_METADATA as any,
        featureOptions: {},
        nodeFeatures: {},
        loading: false,
        featuresLoading: false,
        error: null,
      },
    },
  });

const VALID_CONFIG = { database: 'docs', table_name: 'chunks' };

describe('VectorDBPanelBody SingleStore provider selection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('lists singlestore among the providers declared in operator metadata', () => {
    renderPanel(<VectorDBPanelBody controller={makeController()} />);

    fireEvent.click(screen.getByRole('combobox', { name: /^provider$/i }));

    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual([
      'opensearch',
      'milvus',
      'weaviate',
      'singlestore',
    ]);
  });

  it('switching to SingleStore clears the previous provider configuration and mappings', () => {
    const controller = makeController({
      provider: 'milvus',
      providerConfig: { host: 'h', collection_name: 'c' },
      featureMappings: [{ feature_name: 'content', mapped_column_name: 'text' }],
    });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    selectOption(/^provider$/i, 'singlestore');

    expect(controller.updatePropertyValue).toHaveBeenCalledWith({ name: 'provider' }, 'singlestore');
    expect(controller.updatePropertyValue).toHaveBeenCalledWith({ name: 'provider_config' }, {});
    expect(controller.updatePropertyValue).toHaveBeenCalledWith({ name: 'feature_mappings' }, []);
  });

  it('renders the SingleStore controls and no other provider controls', () => {
    renderPanel(<VectorDBPanelBody controller={makeController()} />);

    expect(screen.getByLabelText('Host')).toHaveValue('localhost');
    expect(screen.getByLabelText('Port')).toHaveValue('3306');
    expect(screen.getByLabelText('Database')).toBeInTheDocument();
    expect(screen.getByLabelText('Table name')).toBeInTheDocument();
    expect(screen.getByLabelText('Username')).toHaveValue('root');
    expect(document.getElementById('singlestore-password')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /ssl mode/i })).toBeInTheDocument();
    expect(screen.getByLabelText('CA bundle path')).toBeInTheDocument();
    expect(screen.queryByLabelText(/use ssl/i)).toBeNull();
    expect(document.getElementById('weaviate-host')).toBeNull();
  });

  it('hides the structured keys from the Advanced JSON field and keeps the others', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: { ...VALID_CONFIG, host: 'db', ssl_mode: 'require', batch_size: 50, index_type: 'flat' },
        })}
      />
    );

    const advanced = document.getElementById('vectordb-provider-config-textarea') as HTMLTextAreaElement;
    expect(JSON.parse(advanced.value)).toEqual({ batch_size: 50, index_type: 'flat' });
  });
});

describe('VectorDBPanelBody SingleStore configuration writes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('writes a database edit as one complete configuration', () => {
    const controller = makeController({ providerConfig: { host: 'db' } });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    fireEvent.change(screen.getByLabelText('Database'), { target: { value: 'docs' } });

    expect(configWrites(controller)).toEqual([{ host: 'db', database: 'docs' }]);
  });

  it('writes the selected SSL mode', () => {
    const controller = makeController({ providerConfig: VALID_CONFIG });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    selectOption(/ssl mode/i, 'Verify identity');

    expect(configWrites(controller)).toEqual([{ ...VALID_CONFIG, ssl_mode: 'verify_identity' }]);
  });
});

describe('VectorDBPanelBody SingleStore validation gating', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('opens the tearsheet for a valid configuration with the defaults merged in', () => {
    renderPanel(<VectorDBPanelBody controller={makeController({ providerConfig: VALID_CONFIG })} />);

    clickAddFeatureMappings();

    expect(JSON.parse(screen.getByTestId('tearsheet').textContent ?? '{}')).toEqual({
      host: 'localhost',
      port: 3306,
      user: 'root',
      ssl_mode: 'require',
      ...VALID_CONFIG,
    });
  });

  it('shows no error before the user edits a field or tries to open', () => {
    renderPanel(<VectorDBPanelBody controller={makeController()} />);

    expect(screen.queryByText('This field is required')).toBeNull();
  });

  it('blocks the open for a missing database, shows the error and focuses the field', async () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { table_name: 'chunks' } })} />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(enrichFlowFeaturesForNode).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Database')).toHaveAttribute('data-invalid', 'true');
    expect(screen.getByText('This field is required')).toBeInTheDocument();
    await waitFor(() => { expect(screen.getByLabelText('Database')).toHaveFocus(); });
  });

  it('blocks the open for a missing table name', async () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { database: 'docs' } })} />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    await waitFor(() => { expect(screen.getByLabelText('Table name')).toHaveFocus(); });
  });

  it('blocks the open for a password with SSL mode disable and focuses the SSL mode', async () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: { ...VALID_CONFIG, ssl_mode: 'disable', password: 'secret' },  // pragma: allowlist secret
        })}
      />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(enrichFlowFeaturesForNode).not.toHaveBeenCalled();
    expect(screen.getAllByText(/Encryption must be on when a password is set/).length).toBeGreaterThan(0);
    await waitFor(() => { expect(screen.getByRole('combobox', { name: /ssl mode/i })).toHaveFocus(); });
  });

  it('expands a collapsed Connection section and focuses the invalid field', async () => {
    renderPanel(<VectorDBPanelBody controller={makeController()} />);
    const heading = screen.getByRole('button', { name: /^connection$/i });
    fireEvent.click(heading);
    expect(heading).toHaveAttribute('aria-expanded', 'false');

    clickAddFeatureMappings();

    await waitFor(() => { expect(heading).toHaveAttribute('aria-expanded', 'true'); });
    await waitFor(() => { expect(screen.getByLabelText('Database')).toHaveFocus(); });
  });

  it('blocks the open for a blank user and expands Authentication', async () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { ...VALID_CONFIG, user: '' } })} />
    );
    const heading = screen.getByRole('button', { name: /^authentication$/i });
    fireEvent.click(heading);

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    await waitFor(() => { expect(heading).toHaveAttribute('aria-expanded', 'true'); });
    await waitFor(() => { expect(screen.getByLabelText('Username')).toHaveFocus(); });
  });

  it('does not gate the other providers on SingleStore rules', () => {
    renderPanel(<VectorDBPanelBody controller={makeController({ provider: 'milvus' })} />);

    clickAddFeatureMappings();

    expect(screen.getByTestId('tearsheet')).toBeInTheDocument();
  });
});

describe('SingleStore provider configuration entry', () => {
  it('maps the resource, similarity and sparse settings to SingleStore keys', () => {
    const cfg = getProviderConfig('singlestore');

    expect(cfg.resourceNameKey).toBe('table_name');
    expect(cfg.resourceLabel).toBe('table');
    expect(cfg.similarityKey).toBe('distance_metric');
    expect(cfg.defaultSimilarityValues).toEqual(['dot_product', 'euclidean_distance']);
    expect(cfg.hasEngine).toBe(false);
    expect(cfg.supportsSparse).toBe(true);
    expect(cfg.sparseLabel).toBe('bm25');
    expect(cfg.advancedOnlyKeys).toEqual(['index_type']);
    expect(cfg.connectionKeys).toEqual(
      expect.arrayContaining(['host', 'port', 'database', 'user', 'password', 'ssl_mode', 'ssl_ca'])
    );
  });

  it('validates new table names as identifiers of at most 64 characters', () => {
    const pattern = getProviderConfig('singlestore').resourceNameValidation?.pattern as RegExp;

    expect(pattern.test('docpipe_chunks')).toBe(true);
    expect(pattern.test('_t1')).toBe(true);
    expect(pattern.test('x'.repeat(64))).toBe(true);
    expect(pattern.test('x'.repeat(65))).toBe(false);
    expect(pattern.test('1table')).toBe(false);
    expect(pattern.test('my-table')).toBe(false);
  });
});
