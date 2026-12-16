import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor, within } from '@testing-library/react';
import { renderWithProviders } from '../../../../../utils/renderWithProviders';
import { VectorDBPanelBody } from '@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDB';
import { enrichFlowFeaturesForNode } from '@/components/PropertiesPanel/CustomPanels/VectorDB/vectordb-enrichment';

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
        },
      },
    },
  },
};

interface PanelState {
  provider?: string;
  providerConfig?: Record<string, unknown> | string;
  featureMappings?: unknown[];
  addSparseVector?: boolean;
}

const makeController = ({
  provider = 'weaviate',
  providerConfig = {},
  featureMappings = [],
  addSparseVector,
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
    if (p.name === 'add_sparse_vector') return addSparseVector;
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

function createOperatorsState(metadata: Record<string, unknown> = PROVIDERS_METADATA) {
  return {
    operators: {
      metadata: metadata as any,
      featureOptions: {},
      nodeFeatures: {},
      loading: false,
      featuresLoading: false,
      error: null,
    },
  };
}

const renderPanel = (
  ui: React.ReactElement,
  options?: Parameters<typeof renderWithProviders>[1]
) =>
  renderWithProviders(ui, {
    preloadedState: {
      ...createOperatorsState(PROVIDERS_METADATA),
      ...options?.preloadedState,
    },
    ...options,
  });

describe('VectorDBPanelBody provider selection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('lists the providers declared in operator metadata', () => {
    renderPanel(<VectorDBPanelBody controller={makeController()} />);

    fireEvent.click(screen.getByRole('combobox', { name: /^provider$/i }));

    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual([
      'opensearch',
      'milvus',
      'weaviate',
    ]);
  });

  it('switching to Weaviate clears the previous provider configuration and mappings', () => {
    const controller = makeController({
      provider: 'milvus',
      providerConfig: { host: 'h', collection_name: 'c' },
      featureMappings: [{ feature_name: 'content', mapped_column_name: 'text' }],
    });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    selectOption(/^provider$/i, 'weaviate');

    expect(controller.updatePropertyValue).toHaveBeenCalledWith({ name: 'provider' }, 'weaviate');
    expect(controller.updatePropertyValue).toHaveBeenCalledWith({ name: 'provider_config' }, {});
    expect(controller.updatePropertyValue).toHaveBeenCalledWith({ name: 'feature_mappings' }, []);
  });

  it('renders Weaviate controls, not another provider\'s, for the weaviate provider', () => {
    renderPanel(<VectorDBPanelBody controller={makeController()} />);

    expect(screen.getByRole('combobox', { name: /connection type/i })).toBeInTheDocument();
    expect(document.getElementById('weaviate-host')).toBeInTheDocument();
    expect(screen.queryByLabelText(/use ssl/i)).toBeNull();
  });
});

describe('VectorDBPanelBody Weaviate configuration writes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('switching to Weaviate Cloud writes the connection type and drops custom endpoint keys in one write', () => {
    const controller = makeController({
      providerConfig: { host: 'db', port: 8080, grpc_port: 50051, collection_name: 'Docs' },
    });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    selectOption(/connection type/i, 'Weaviate Cloud');

    expect(configWrites(controller)).toEqual([{ connection_type: 'cloud', collection_name: 'Docs' }]);
  });

  it('switching the authentication method replaces credentials and keeps unrelated keys in one write', () => {
    const controller = makeController({
      providerConfig: { host: 'db', secure: true, auth_type: 'api_key', api_key: 'k' },
    });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    selectOption(/authentication method/i, 'Bearer token');

    expect(configWrites(controller)).toEqual([
      { host: 'db', secure: true, auth_type: 'bearer_token' },
    ]);
  });

  it('stores an explicit gRPC TLS choice and removes it again for "Same as HTTP"', () => {
    const controller = makeController({ providerConfig: { host: 'db', grpc_secure: false } });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    selectOption(/grpc tls/i, 'Same as HTTP');

    expect(configWrites(controller)).toEqual([{ host: 'db' }]);
  });

  it('keeps an unset gRPC host out of the saved configuration', () => {
    const controller = makeController({ providerConfig: { host: 'db', grpc_host: 'g' } });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    fireEvent.change(document.getElementById('weaviate-grpc-host') as HTMLElement, { target: { value: '' } });

    expect(configWrites(controller)).toEqual([{ host: 'db' }]);
  });
});

describe('VectorDBPanelBody Weaviate validation gating', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('opens the tearsheet for a valid configuration', () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { host: 'db', port: 8080 } })} />
    );

    clickAddFeatureMappings();

    expect(screen.getByTestId('tearsheet')).toBeInTheDocument();
  });

  it('blocks an unsupported connection type and focuses the selector', async () => {
    const controller = makeController({ providerConfig: { connection_type: 'self-hosted' } });
    renderPanel(<VectorDBPanelBody controller={controller} />);
    clickAddFeatureMappings();
    const selector = screen.getByRole('combobox', { name: /connection type/i });
    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(document.getElementById('weaviate-host')).toBeNull();
    expect(document.getElementById('weaviate-connection-type')).toHaveAttribute('data-invalid', 'true');
    expect(screen.getByText('Select Custom endpoint or Weaviate Cloud')).toBeInTheDocument();
    expect(selector).toHaveAccessibleDescription('Select Custom endpoint or Weaviate Cloud');
    await waitFor(() => { expect(selector).toHaveFocus(); });
  });

  it.each([undefined, 'vault://provider/'])('focuses the auth selector when a saved client password is invalid (%s)', async (password) => {
    const controller = makeController({ providerConfig: { auth_type: 'client_password', secure: true, username: 'alice', password } });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    clickAddFeatureMappings();

    const selector = screen.getByRole('combobox', { name: /authentication method/i });
    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(selector).toHaveAccessibleDescription(/saved username or password is missing or invalid/i);
    await waitFor(() => { expect(selector).toHaveFocus(); });
    expect(configWrites(controller)).toEqual([]);
  });

  it('allows a valid backend-only auth configuration without rewriting it', () => {
    const providerConfig = { auth_type: 'client_password', secure: true, username: '$WEAVIATE_USER', password: '$WEAVIATE_PASSWORD' };
    const controller = makeController({ providerConfig });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    clickAddFeatureMappings();

    expect(JSON.parse(screen.getByTestId('tearsheet').textContent ?? '{}')).toMatchObject(providerConfig);
    expect(configWrites(controller)).toEqual([]);
  });

  it('blocks the open for a missing cluster URL, shows the error, and focuses the field', async () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { connection_type: 'cloud' } })} />
    );

    expect(screen.queryByText('This field is required')).toBeNull();
    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(enrichFlowFeaturesForNode).not.toHaveBeenCalled();
    expect(screen.getByText('This field is required')).toBeInTheDocument();
    await waitFor(() => { expect(document.getElementById('weaviate-cluster-url')).toHaveFocus(); });
  });

  it('focuses the first invalid field in visual order', async () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: { host: 'db', port: 70000, auth_type: 'api_key', secure: true, api_key: '' },
        })}
      />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    await waitFor(() => { expect(document.getElementById('weaviate-port')).toHaveFocus(); });
  });

  it('expands a collapsed Authentication section and focuses the invalid credential field', async () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: { host: 'db', secure: true, auth_type: 'api_key', api_key: '' },
        })}
      />
    );
    const authHeading = screen.getByRole('button', { name: /^authentication$/i });
    fireEvent.click(authHeading);
    expect(authHeading).toHaveAttribute('aria-expanded', 'false');

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    await waitFor(() => { expect(authHeading).toHaveAttribute('aria-expanded', 'true'); });
    await waitFor(() => { expect(document.getElementById('weaviate-api-key')).toHaveFocus(); });
  });

  it('expands a collapsed Connection section and focuses the invalid connection field', async () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { connection_type: 'cloud' } })} />
    );
    const connectionHeading = screen.getByRole('button', { name: /^connection$/i });
    fireEvent.click(connectionHeading);
    expect(connectionHeading).toHaveAttribute('aria-expanded', 'false');

    clickAddFeatureMappings();

    await waitFor(() => { expect(connectionHeading).toHaveAttribute('aria-expanded', 'true'); });
    await waitFor(() => { expect(document.getElementById('weaviate-cluster-url')).toHaveFocus(); });
  });

  it('blocks the open when authentication is configured without TLS and explains why', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: { host: 'db', auth_type: 'api_key', api_key: 'k' },
        })}
      />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(enrichFlowFeaturesForNode).not.toHaveBeenCalled();
    const tlsToggle = screen.getByRole('switch', { name: /http tls/i });
    expect(tlsToggle).toHaveAttribute('aria-invalid', 'true');
    expect(tlsToggle).toHaveAccessibleDescription(/both http and grpc must use tls/i);
  });

  it('announces the TLS error in Authentication when a method is selected with Connection collapsed', () => {
    const controller = makeController({ providerConfig: { host: 'db' } });
    const { rerender } = renderPanel(<VectorDBPanelBody controller={controller} />);
    const connection = screen.getByRole('button', { name: /^connection$/i });
    const authentication = screen.getByRole('button', { name: /^authentication$/i });
    fireEvent.click(connection);
    expect(connection).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('TLS required')).not.toBeInTheDocument();

    selectOption(/authentication method/i, 'API key');
    rerender(<VectorDBPanelBody controller={makeController({ providerConfig: configWrites(controller)[0] })} />);

    const alert = within(authentication.closest('li') as HTMLElement)
      .getByText(/both http and grpc must use tls/i);
    expect(alert.closest('[role="alert"]')).toBeInTheDocument();
    expect(alert).toBeVisible();
    expect(screen.getAllByText('TLS required')).toHaveLength(1);
    expect(connection).toHaveAttribute('aria-expanded', 'false');
  });

  it('blocks opening mappings for a padded gRPC host and focuses that field', async () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { grpc_host: ' grpc.example.com ' } })} />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(enrichFlowFeaturesForNode).not.toHaveBeenCalled();
    const field = screen.getByRole('textbox', { name: /grpc host/i });
    expect(field).toHaveAttribute('aria-invalid', 'true');
    expect(field).toHaveAccessibleErrorMessage(/remove spaces before or after the address/i);
    await waitFor(() => { expect(field).toHaveFocus(); });
  });

  it.each([123, true, {}])('blocks opening mappings for a non-string host (%j)', async (host) => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { host } })} />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    const field = screen.getByRole('textbox', { name: /^host$/i });
    expect(field).toHaveValue('');
    expect(field).toHaveAccessibleErrorMessage('This field is required');
    await waitFor(() => { expect(field).toHaveFocus(); });
  });

  it('blocks the open for a credential left as an empty Vault reference and marks the field invalid', async () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: { host: 'db', secure: true, auth_type: 'api_key', api_key: 'vault://' },
        })}
      />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(enrichFlowFeaturesForNode).not.toHaveBeenCalled();
    expect(document.getElementById('weaviate-api-key')).toHaveAttribute('aria-invalid', 'true');
    await waitFor(() => { expect(document.getElementById('weaviate-api-key')).toHaveFocus(); });
  });

  it('blocks the open for a Vault reference without a path and shows the field error', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: { host: 'db', secure: true, auth_type: 'api_key', api_key: 'vault://hashicorp' },
        })}
      />
    );

    clickAddFeatureMappings();

    expect(screen.queryByTestId('tearsheet')).toBeNull();
    expect(screen.getByText(/enter one vault reference as vault:\/\/provider\/path/i)).toBeInTheDocument();
  });

  it('accepts a complete Vault reference as a present credential', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          providerConfig: {
            host: 'db',
            secure: true,
            auth_type: 'api_key',
            api_key: 'vault://kv/weaviate/key',
          },
        })}
      />
    );

    clickAddFeatureMappings();

    expect(screen.getByTestId('tearsheet')).toBeInTheDocument();
  });

  it('shows no field errors before the user edits or attempts to open', () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: { connection_type: 'cloud' } })} />
    );

    expect(screen.queryByText('This field is required')).toBeNull();
    expect(document.getElementById('weaviate-cluster-url')).not.toHaveAttribute('aria-invalid', 'true');
  });
});

describe('VectorDBPanelBody Weaviate Advanced JSON and enrichment payload', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  const savedConfig = {
    host: 'db',
    collection_name: 'Docs',
    distance_metric: 'cosine',
    index_type: 'hnsw',
    index_parameters: { ef: 64 },
    custom_option: 'x',
  };

  const advancedValue = (): Record<string, unknown> =>
    JSON.parse((document.getElementById('vectordb-provider-config-textarea') as HTMLTextAreaElement).value) as Record<string, unknown>;

  it('shows index_type, index_parameters and unrelated keys in Advanced JSON but not managed keys', () => {
    renderPanel(
      <VectorDBPanelBody controller={makeController({ providerConfig: savedConfig })} />
    );

    expect(advancedValue()).toEqual({
      index_type: 'hnsw',
      index_parameters: { ef: 64 },
      custom_option: 'x',
    });
  });

  it('keeps managed keys winning and preserves index_parameters when Advanced JSON is edited', () => {
    const controller = makeController({ providerConfig: savedConfig });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    fireEvent.change(document.getElementById('vectordb-provider-config-textarea') as HTMLElement, {
      target: { value: JSON.stringify({ host: 'evil', index_parameters: { ef: 128 }, custom_option: 'y' }) },
    });

    expect(configWrites(controller)).toEqual([
      {
        host: 'db',
        collection_name: 'Docs',
        distance_metric: 'cosine',
        index_parameters: { ef: 128 },
        custom_option: 'y',
      },
    ]);
  });

  it('keeps index_parameters across a connection type switch', () => {
    const controller = makeController({ providerConfig: savedConfig });
    renderPanel(<VectorDBPanelBody controller={controller} />);

    selectOption(/connection type/i, 'Weaviate Cloud');

    expect(configWrites(controller)[0]).toMatchObject({
      connection_type: 'cloud',
      index_parameters: { ef: 64 },
    });
  });

  it('sends displayed defaults to enrichment and omits index settings and unset gRPC fields', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({ providerConfig: { ...savedConfig, host: 'db' } })}
      />
    );

    clickAddFeatureMappings();

    const sent = JSON.parse(screen.getByTestId('tearsheet').textContent ?? '{}') as Record<string, unknown>;
    expect(sent).toMatchObject({ connection_type: 'custom', host: 'db', port: 8080, secure: false });
    expect(sent).not.toHaveProperty('index_type');
    expect(sent).not.toHaveProperty('index_parameters');
    expect(sent).not.toHaveProperty('grpc_host');
    expect(sent).not.toHaveProperty('grpc_secure');
  });
});

describe('VectorDBPanelBody OpenSearch and Milvus regressions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('keeps the OpenSearch algorithm and index name out of Advanced JSON but retains its parameters', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          provider: 'opensearch',
          providerConfig: {
            host: 'h', index_name: 'idx', space_type: 'l2', engine: 'faiss', algorithm: 'hnsw',
            index_parameters: { m: 16 },
          },
        })}
      />
    );

    const advanced = JSON.parse(
      (document.getElementById('vectordb-provider-config-textarea') as HTMLTextAreaElement).value
    ) as Record<string, unknown>;
    expect(advanced).toEqual({ index_parameters: { m: 16 } });
  });

  it('keeps the Milvus index type out of Advanced JSON but retains its parameters', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({
          provider: 'milvus',
          providerConfig: {
            host: 'h', collection_name: 'c', metric_type: 'L2', index_type: 'HNSW',
            index_parameters: { M: 16 },
          },
        })}
      />
    );

    const advanced = JSON.parse(
      (document.getElementById('vectordb-provider-config-textarea') as HTMLTextAreaElement).value
    ) as Record<string, unknown>;
    expect(advanced).toEqual({ index_parameters: { M: 16 } });
  });

  it('does not render Weaviate controls for OpenSearch or Milvus', () => {
    const { unmount } = renderPanel(
      <VectorDBPanelBody controller={makeController({ provider: 'opensearch' })} />
    );
    expect(document.getElementById('weaviate-host')).toBeNull();
    unmount();

    renderPanel(<VectorDBPanelBody controller={makeController({ provider: 'milvus' })} />);
    expect(document.getElementById('weaviate-host')).toBeNull();
  });

  it('does not gate the tearsheet on Weaviate validation for other providers', () => {
    renderPanel(
      <VectorDBPanelBody
        controller={makeController({ provider: 'opensearch', providerConfig: { host: 'h' } })}
      />
    );

    clickAddFeatureMappings();

    expect(screen.getByTestId('tearsheet')).toBeInTheDocument();
  });
});
