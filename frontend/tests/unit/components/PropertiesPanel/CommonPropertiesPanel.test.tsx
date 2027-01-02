import { describe, it, expect, vi } from 'vitest';
import { act, screen } from '@testing-library/react';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { CommonPropertiesPanel } from '@/components/PropertiesPanel';
import { ingestOperatorFixture } from '../../../mocks/fixtures/operator.fixture';
import { OPERATOR_ERROR_CODES } from '@/constants/operators';
import { setError, setOperatorMetadata } from '@/slices/operatorsSlice';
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
  function createOperatorsState({
    metadata = {},
    loading = false,
    error = null,
  }: {
    metadata?: Record<string, OperatorMetadata>;
    loading?: boolean;
    error?: string | null;
  } = {}) {
    return {
      operators: {
        metadata,
        featureOptions: {},
        nodeFeatures: {},
        loading,
        featuresLoading: false,
        error,
      },
    };
  }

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

  it('renders without crashing when controller is undefined', () => {
    const { container } = renderWithProviders(
      <CommonPropertiesPanel controller={undefined} />
    );
    expect(container).toBeTruthy();
  });

  describe('Configuration tab loading and error states', () => {

    it('shows loading indicator with accessible status text when metadata is in flight', () => {
      const controller = makeController({}, 'ingest_source');
      const { container } = renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({ loading: true }),
      });

      expect(screen.getByText('Loading configuration parameters...')).toBeDefined();
      expect(container.querySelector('[aria-live="polite"]')?.textContent).toContain(
        'Loading configuration parameters...'
      );
      expect(screen.queryByRole('combobox')).toBeNull();
      expect(controller.updatePropertyValue).not.toHaveBeenCalled();
    });

    it('shows error notification with role=alert when metadata fetch failed', () => {
      const controller = makeController({}, 'ingest_source');
      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({
          loading: false,
          error: OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED,
        }),
      });

      const errorText = screen.getByText('Failed to load operator configuration');
      expect(errorText).toBeDefined();
      const notification = errorText.closest('.cds--inline-notification');
      expect(notification?.getAttribute('role')).toBe('alert');
      expect(screen.queryByText('Loading configuration parameters...')).toBeNull();
      expect(controller.updatePropertyValue).not.toHaveBeenCalled();
    });

    it('shows error notification when fetch succeeded but metadata has no attributes for the operator', () => {
      const controller = makeController({}, 'ingest_source');
      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({
          loading: false,
          error: null,
          metadata: {},
        }),
      });

      const errorText = screen.getByText('Failed to load operator configuration');
      expect(errorText).toBeDefined();
      const notification = errorText.closest('.cds--inline-notification');
      expect(notification?.getAttribute('role')).toBe('alert');
    });

    it('renders form immediately without loading or error flash when metadata is already loaded', () => {
      const controller = makeController({}, 'ingest_source');
      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({
          loading: false,
          error: null,
          metadata: { ingest_source: ingestOperatorFixture },
        }),
      });

      expect(screen.queryByText('Loading configuration parameters...')).toBeNull();
      expect(screen.queryByText('Failed to load operator configuration')).toBeNull();
      expect(screen.getByText('Select provider')).toBeDefined();
    });

    it('shows placeholder message for an unknown operator with no registered panel', () => {
      const controller = makeController({}, 'unknown_operator');
      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({ loading: false }),
      });

      expect(screen.getByText('Configuration parameters will be displayed here')).toBeDefined();
    });

    it.each([
      ['a missing operator entry', { chunker: ingestOperatorFixture }],
      ['an empty operator entry', { ingest_source: { ...ingestOperatorFixture, attributes: {} } }],
    ])('shows the error state for %s', (_name, metadata) => {
      const controller = makeController({}, 'ingest_source');
      renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({ metadata }),
      });

      expect(screen.getByText('Failed to load operator configuration')).toBeDefined();
    });

    it('replaces the loading state with the form when the metadata arrives', () => {
      const controller = makeController({}, 'ingest_source');
      const { store } = renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({ loading: true }),
      });
      expect(screen.getByText('Loading configuration parameters...')).toBeDefined();

      act(() => {
        store.dispatch(setOperatorMetadata({ ingest_source: ingestOperatorFixture }));
      });

      expect(screen.queryByText('Loading configuration parameters...')).toBeNull();
      expect(screen.getByText('Select provider')).toBeDefined();
    });

    it('replaces the loading state with the error state when the fetch fails', () => {
      const controller = makeController({}, 'ingest_source');
      const { store } = renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
        preloadedState: createOperatorsState({ loading: true }),
      });

      act(() => {
        store.dispatch(setError(OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED));
      });

      expect(screen.queryByText('Loading configuration parameters...')).toBeNull();
      expect(screen.getByText('Failed to load operator configuration')).toBeDefined();
    });

    describe('Metadata-independent operator (ededup as the example)', () => {
      it.each([
        ['metadata is empty', { loading: false }],
        ['loading is true', { loading: true }],
        ['the metadata fetch failed', { loading: false, error: OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED }],
      ])('renders the ededup form when %s', (_name, state) => {
        const controller = makeController({}, 'ededup');
        renderWithProviders(<CommonPropertiesPanel controller={controller} />, {
          preloadedState: createOperatorsState(state),
        });

        expect(screen.getByText('No configuration required')).toBeDefined();
        expect(screen.queryByText('Loading configuration parameters...')).toBeNull();
        expect(screen.queryByText('Failed to load operator configuration')).toBeNull();
      });
    });
  });
});
