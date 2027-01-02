import { describe, it, expect, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { CommonPropertiesPanel } from '@/components/PropertiesPanel';
import { ingestOperatorFixture } from '../../../mocks/fixtures/operator.fixture';
import type { OperatorMetadata } from '@/types';

function makeController(
  overrides: Record<string, unknown> = {},
  nodeOp: string = 'chunker'
) {
  return {
    getAppData: vi.fn(() => ({
      nodeId: 'node-1',
      pipelineFlow: {
        pipelines: [
          {
            nodes: [
              {
                id: 'node-1',
                op: nodeOp,
                app_data: { ui_data: { label: nodeOp } },
              },
            ],
          },
        ],
      },
      nodeFeatureMap: {},
      featuresLoading: false,
      ...overrides,
    })),
    getPropertyValue: vi.fn(() => undefined),
    getPropertyValues: vi.fn(() => ({})),
    updatePropertyValue: vi.fn(),
    setSaveButtonDisable: vi.fn(),
    ...overrides,
  };
}

describe('CommonPropertiesPanel', () => {
  it('renders without crashing with a valid controller', () => {
    const controller = makeController();
    const { container } = renderWithProviders(
      <CommonPropertiesPanel controller={controller} />
    );
    expect(container).toBeTruthy();
  });

  it('renders the Configuration tab', () => {
    const controller = makeController();
    renderWithProviders(<CommonPropertiesPanel controller={controller} />);
    expect(screen.getByText('Configuration')).toBeDefined();
  });

  it('renders the Input tab', () => {
    const controller = makeController();
    renderWithProviders(<CommonPropertiesPanel controller={controller} />);
    expect(screen.getByText('Input')).toBeDefined();
  });

  it('renders the Output tab', () => {
    const controller = makeController();
    renderWithProviders(<CommonPropertiesPanel controller={controller} />);
    expect(screen.getByText('Output')).toBeDefined();
  });

  it('disables Save on mount when the stored chunker chunk_size is out of range', () => {
    const controller = makeController();
    controller.getPropertyValues.mockReturnValue({ chunk_type: 'simple', chunk_size: 100 });
    renderWithProviders(<CommonPropertiesPanel controller={controller} />);
    expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
  });

  it('enables Save on mount when the stored chunker chunk_size is within range', () => {
    const controller = makeController();
    controller.getPropertyValues.mockReturnValue({ chunk_type: 'hybrid', chunk_size: 512 });
    renderWithProviders(<CommonPropertiesPanel controller={controller} />);
    expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
  });

  it('renders without crashing when controller is undefined', () => {
    const { container } = renderWithProviders(
      <CommonPropertiesPanel controller={undefined} />
    );
    expect(container).toBeTruthy();
  });

  it('renders read-only panel without fieldset disabled or inline notification and keeps tabs interactive', () => {
    const controller = makeController({
      readOnly: true,
      readOnlyReason: 'You need the editor role to do this',
    });
    const { container } = renderWithProviders(
      <CommonPropertiesPanel controller={controller} />
    );

    expect(container.querySelector('fieldset[disabled]')).toBeNull();
    expect(container.querySelector('.cds--inline-notification')).toBeNull();
    expect(screen.queryByRole('button', { name: /edit display name/i })).toBeNull();
    expect(controller.setSaveButtonDisable).toHaveBeenCalledWith(true);

    // Tabs remain interactive in read-only mode
    fireEvent.click(screen.getByRole('tab', { name: 'Output' }));
    expect(screen.getByRole('tab', { name: 'Output' })).toHaveAttribute('aria-selected', 'true');
  });

  it('shows edit display name button in editable mode', () => {
    const controller = makeController({ readOnly: false });
    renderWithProviders(<CommonPropertiesPanel controller={controller} />);

    expect(screen.getByRole('button', { name: /edit display name/i })).toBeInTheDocument();
  });

  it('renders plain informational text without InlineNotification for DocQuality in read-only mode', () => {
    const controller = makeController({
      pipelineFlow: {
        pipelines: [{ nodes: [{ id: 'node-1', op: 'doc_quality', app_data: { ui_data: { label: 'DocQuality' } } }] }],
      },
      readOnly: true,
      readOnlyReason: 'You need the editor role to do this',
    });
    const { container } = renderWithProviders(
      <CommonPropertiesPanel controller={controller} />
    );

    expect(container.querySelector('.cds--inline-notification')).toBeNull();
    expect(screen.getByText('No configuration required')).toBeInTheDocument();
  });

  it('renders plain informational text without InlineNotification for Ededup in read-only mode', () => {
    const controller = makeController({
      pipelineFlow: {
        pipelines: [{ nodes: [{ id: 'node-1', op: 'ededup', app_data: { ui_data: { label: 'Ededup' } } }] }],
      },
      readOnly: true,
      readOnlyReason: 'Only the owner or an administrator can change this',
    });
    const { container } = renderWithProviders(
      <CommonPropertiesPanel controller={controller} />
    );

    expect(container.querySelector('.cds--inline-notification')).toBeNull();
    expect(screen.getByText('No configuration required')).toBeInTheDocument();
  });

  describe('Redux-driven required-field validation', () => {
    function createOperatorsState(metadata: Record<string, OperatorMetadata> = {}) {
      return {
        operators: {
          metadata,
          featureOptions: {},
          nodeFeatures: {},
          loading: false,
          featuresLoading: false,
          error: null,
        },
      };
    }

    const ingestMetadata: Record<string, OperatorMetadata> = {
      ingest_source: ingestOperatorFixture,
    };

    const embeddingsMetadata: Record<string, OperatorMetadata> = {
      embeddings: {
        label: 'Embeddings',
        category: 'Functional',
        description: 'Vector embeddings generation',
        features: {},
        required_features: [],
        attributes: {
          provider: {
            type: 'string',
            description: 'Embeddings provider',
            required: true,
            default: null,
            available_for_filter: null,
            available_for_vector_db: null,
          },
          model_name: {
            type: 'string',
            description: 'Model name',
            required: true,
            default: null,
            available_for_filter: null,
            available_for_vector_db: null,
          },
          api_key: {
            type: 'string',
            description: 'API key',
            required: false,
            default: null,
            available_for_filter: null,
            available_for_vector_db: null,
          },
        },
      },
    };

    it('disables Save on mount when a required parameter (provider) defined in Redux operator metadata is missing', () => {
      const controller = makeController({}, 'ingest_source');
      controller.getPropertyValues.mockReturnValue({});

      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState(ingestMetadata),
      });

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
    });


    it('disables Save on mount when a required parameter (provider) defined in Redux operator metadata is empty string', () => {
      const controller = makeController({}, 'ingest_source');
      controller.getPropertyValues.mockReturnValue({ provider: '' });

      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState(ingestMetadata),
      });

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
    });

    it('enables Save on mount when all required parameters are satisfied and all validation conditions pass', () => {
      const controller = makeController({}, 'ingest_source');
      controller.getPropertyValues.mockReturnValue({
        provider: 'filesystem',
      });

      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState(ingestMetadata),
      });

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
    });

    it('enables Save on mount when optional parameters (paths) are omitted but required parameters are satisfied', () => {
      const controller = makeController({}, 'ingest_source');
      // provider is satisfied; paths (optional) is omitted
      controller.getPropertyValues.mockReturnValue({
        provider: 'filesystem',
        paths: undefined,
      });

      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState(ingestMetadata),
      });

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
    });

    it('disables Save on mount when one of multiple required parameters in Redux operator metadata is missing', () => {
      const controller = makeController({}, 'embeddings');
      // provider provided, but model_name missing
      controller.getPropertyValues.mockReturnValue({
        provider: 'watsonx',
      });

      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState(embeddingsMetadata),
      });

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
    });

    it('enables Save on mount when all multiple required parameters are satisfied and all validation conditions pass', () => {
      const controller = makeController({}, 'embeddings');
      controller.getPropertyValues.mockReturnValue({
        provider: 'watsonx',
        model_name: 'ibm/slate-125m-english-rtrvr',
      });

      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState(embeddingsMetadata),
      });

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
    });

    it('combines Redux-driven required parameter validation with operator-specific value validators for Chunker', () => {
      const chunkerMetadata: Record<string, OperatorMetadata> = {
        chunker: {
          label: 'Chunker',
          category: 'Functional',
          description: 'Chunker operator',
          features: {},
          required_features: [],
          attributes: {
            chunk_size: {
              type: 'number',
              description: 'Size of chunk',
              required: true,
              default: 512,
              available_for_filter: null,
              available_for_vector_db: null,
            },
          },
        },
      };

      // Case 1: chunk_size missing -> disabled (true) by required-field validation
      const controllerMissing = makeController({}, 'chunker');
      controllerMissing.getPropertyValues.mockReturnValue({ chunk_type: 'simple' });
      const { unmount: unmount1 } = renderWithProviders(
        <CommonPropertiesPanel controller={controllerMissing} />,
        { preloadedState: createOperatorsState(chunkerMetadata) }
      );
      expect(controllerMissing.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
      unmount1();

      // Case 2: chunk_size present but out of range (100 < 128 for simple) -> disabled (true) by value validator
      const controllerInvalidVal = makeController({}, 'chunker');
      controllerInvalidVal.getPropertyValues.mockReturnValue({ chunk_type: 'simple', chunk_size: 100 });
      const { unmount: unmount2 } = renderWithProviders(
        <CommonPropertiesPanel controller={controllerInvalidVal} />,
        { preloadedState: createOperatorsState(chunkerMetadata) }
      );
      expect(controllerInvalidVal.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
      unmount2();

      // Case 3: chunk_size present and in valid range -> enabled (false) when all conditions pass
      const controllerValid = makeController({}, 'chunker');
      controllerValid.getPropertyValues.mockReturnValue({ chunk_type: 'simple', chunk_size: 512 });
      renderWithProviders(
        <CommonPropertiesPanel controller={controllerValid} />,
        { preloadedState: createOperatorsState(chunkerMetadata) }
      );
      expect(controllerValid.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
    });

    it('keeps Save disabled on mount when all required parameters are satisfied but isReadOnly is true', () => {
      const controller = makeController({ readOnly: true }, 'ingest_source');
      controller.getPropertyValues.mockReturnValue({
        provider: 'filesystem',
      });

      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState(ingestMetadata),
      });

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
    });
  });
});
