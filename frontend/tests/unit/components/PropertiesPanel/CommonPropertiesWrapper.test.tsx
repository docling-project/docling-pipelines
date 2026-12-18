import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, screen } from '@testing-library/react';
import { CommonProperties, CanvasController } from '@elyra/canvas';
import { CommonPropertiesWrapper } from '@/components/PropertiesPanel';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { OPERATOR_ERROR_CODES } from '@/constants/operators';
import { setOperatorMetadata } from '@/slices/operatorsSlice';
import type { OperatorMetadata } from '@/types';

/**
 * Simplified view of the callbacks the wrapper passes to Elyra's CommonProperties.
 * Elyra's typings declare the full multi-argument signatures; the wrapper only uses
 * the ones below.
 */
interface WrapperCallbacks {
  applyPropertyChanges: (propertySet: Record<string, unknown>, appData?: Record<string, unknown>) => void;
  closePropertiesDialog: () => void;
  controllerHandler: (controller: unknown) => void;
  propertyListener: (data?: unknown) => void;
}

/** Returns the callbacks from the first CommonProperties render. */
function getCallbacks(): WrapperCallbacks {
  const props = vi.mocked(CommonProperties).mock.calls[0]?.[0];
  if (!props) {
    throw new Error('CommonProperties was not rendered');
  }
  return props.callbacks as unknown as WrapperCallbacks;
}

describe('CommonPropertiesWrapper', () => {
  let mockCanvasController: any;
  let mockPropertiesInfo: Record<string, unknown>;
  let mockOperatorMetadata: Record<string, OperatorMetadata>;
  let mockSetIsDirty: any;
  let mockOnClose: any;

  const renderWrapper = (): void => {
    renderWithProviders(
      <CommonPropertiesWrapper
        propertiesInfo={mockPropertiesInfo}
        canvasController={mockCanvasController}
        selectedOperator="chunker"
        setIsDirty={mockSetIsDirty}
        onClose={mockOnClose}
      />,
      {
        preloadedState: {
          operators: {
            metadata: mockOperatorMetadata,
            featureOptions: {},
            nodeFeatures: {},
            loading: false,
            featuresLoading: false,
            error: null,
          },
        },
      }
    );
  };

  beforeEach(() => {
    vi.clearAllMocks();
    mockCanvasController = new (CanvasController as any)();
    mockPropertiesInfo = {
      parameterDef: { parameters: [] },
      appData: { nodeId: 'node-1' },
    };
    mockOperatorMetadata = {
      chunker: {
        label: 'Chunker',
        category: 'Functional',
        description: null,
        features: {},
        required_features: [],
        attributes: {
          chunk_size: {
            required: true,
            type: 'number',
          },
        },
      },
    };
    mockSetIsDirty = vi.fn();
    mockOnClose = vi.fn();
  });

  it('renders CommonProperties component with expected props and callbacks', () => {
    renderWrapper();

    expect(screen.getByTestId('common-properties')).toBeTruthy();
    expect(CommonProperties).toHaveBeenCalledWith(
      expect.objectContaining({
        propertiesInfo: mockPropertiesInfo,
        propertiesConfig: {
          containerType: 'Custom',
          rightFlyout: true,
          applyPropertiesWithoutEdit: true,
        },
        callbacks: expect.objectContaining({
          applyPropertyChanges: expect.any(Function),
          closePropertiesDialog: expect.any(Function),
          controllerHandler: expect.any(Function),
          propertyListener: expect.any(Function),
        }),
      }),
      expect.anything()
    );
  });

  it('uses the controller provided by controllerHandler when propertyListener fires', () => {
    renderWrapper();

    const callbacks = getCallbacks();
    const mockElyraPropsController = {
      getPropertyValues: vi.fn(() => ({ chunk_size: 500 })),
      setSaveButtonDisable: vi.fn(),
    };

    callbacks.controllerHandler(mockElyraPropsController);
    callbacks.propertyListener({});

    expect(mockElyraPropsController.getPropertyValues).toHaveBeenCalled();
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenCalledWith(false);
  });

  it('propertyListener is a no-op before controllerHandler has provided a controller', () => {
    renderWrapper();

    const callbacks = getCallbacks();

    expect(() => callbacks.propertyListener({})).not.toThrow();
  });

  it('handles applyPropertyChanges by calling canvasController.setNodeParameters and setIsDirty', () => {
    renderWrapper();

    const propertySet = { chunk_size: 500 };
    const appData = { nodeId: 'node-1' };

    getCallbacks().applyPropertyChanges(propertySet, appData);

    expect(mockCanvasController.setNodeParameters).toHaveBeenCalledWith('node-1', propertySet);
    expect(mockSetIsDirty).toHaveBeenCalledWith(true);
  });

  it('handles closePropertiesDialog by dropping the controller and calling onClose', () => {
    renderWrapper();

    const callbacks = getCallbacks();
    const mockElyraPropsController = {
      getPropertyValues: vi.fn(() => ({ chunk_size: 500 })),
      setSaveButtonDisable: vi.fn(),
    };

    callbacks.controllerHandler(mockElyraPropsController);
    mockElyraPropsController.setSaveButtonDisable.mockClear();

    callbacks.closePropertiesDialog();
    callbacks.propertyListener({});

    expect(mockOnClose).toHaveBeenCalled();
    expect(mockElyraPropsController.setSaveButtonDisable).not.toHaveBeenCalled();
  });

  it('propertyListener disables Save for an out-of-range chunker chunk_size and re-enables it when valid', () => {
    renderWrapper();

    const callbacks = getCallbacks();
    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({ chunk_type: 'simple', chunk_size: 499 })),
      setSaveButtonDisable: vi.fn(),
    };

    callbacks.controllerHandler(mockElyraPropsController);
    callbacks.propertyListener({});
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);

    mockElyraPropsController.getPropertyValues.mockReturnValue({ chunk_type: 'simple', chunk_size: 500 });
    callbacks.propertyListener({});
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
  });

  it('propertyListener revalidates chunk_size when chunk_type changes', () => {
    renderWrapper();

    const callbacks = getCallbacks();
    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({ chunk_type: 'simple', chunk_size: 3000 })),
      setSaveButtonDisable: vi.fn(),
    };

    callbacks.controllerHandler(mockElyraPropsController);
    callbacks.propertyListener({});
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(false);

    mockElyraPropsController.getPropertyValues.mockReturnValue({ chunk_type: 'hybrid', chunk_size: 3000 });
    callbacks.propertyListener({});
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
  });

  it('handles propertyListener and calls setSaveButtonDisable based on required param validation', () => {
    renderWrapper();

    const callbacks = getCallbacks();
    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({ chunk_size: undefined })),
      setSaveButtonDisable: vi.fn(),
    };

    callbacks.controllerHandler(mockElyraPropsController);
    callbacks.propertyListener({});

    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenCalledWith(true);

    mockElyraPropsController.getPropertyValues.mockReturnValue({ chunk_size: 500 });
    callbacks.propertyListener({});
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenCalledWith(false);
  });

  it('disables Save when metadata is loading', () => {
    renderWithProviders(
      <CommonPropertiesWrapper
        propertiesInfo={mockPropertiesInfo}
        canvasController={mockCanvasController}
        selectedOperator="chunker"
        setIsDirty={mockSetIsDirty}
        onClose={mockOnClose}
      />,
      {
        preloadedState: {
          operators: {
            metadata: {},
            featureOptions: {},
            nodeFeatures: {},
            loading: true,
            featuresLoading: false,
            error: null,
          },
        },
      }
    );

    const callbacks = getCallbacks();
    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({ chunk_size: 500 })),
      setSaveButtonDisable: vi.fn(),
    };

    callbacks.controllerHandler(mockElyraPropsController);
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);

    callbacks.propertyListener({});
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
  });

  it('keeps Save disabled when readOnly is true', () => {
    renderWithProviders(
      <CommonPropertiesWrapper
        propertiesInfo={mockPropertiesInfo}
        canvasController={mockCanvasController}
        selectedOperator="chunker"
        setIsDirty={mockSetIsDirty}
        onClose={mockOnClose}
        readOnly
      />,
      {
        preloadedState: {
          operators: {
            metadata: mockOperatorMetadata,
            featureOptions: {},
            nodeFeatures: {},
            loading: false,
            featuresLoading: false,
            error: null,
          },
        },
      }
    );

    const callbacks = getCallbacks();
    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({ chunk_size: 500 })),
      setSaveButtonDisable: vi.fn(),
    };

    callbacks.controllerHandler(mockElyraPropsController);
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);

    callbacks.propertyListener({});
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
  });

  it('disables Save when the metadata request failed for an operator that depends on metadata', () => {
    renderWithProviders(
      <CommonPropertiesWrapper
        propertiesInfo={mockPropertiesInfo}
        canvasController={mockCanvasController}
        selectedOperator="chunker"
        setIsDirty={mockSetIsDirty}
        onClose={mockOnClose}
      />,
      {
        preloadedState: {
          operators: {
            metadata: {},
            featureOptions: {},
            nodeFeatures: {},
            loading: false,
            featuresLoading: false,
            error: OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED,
          },
        },
      }
    );

    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({ chunk_size: 500 })),
      setSaveButtonDisable: vi.fn(),
    };

    getCallbacks().controllerHandler(mockElyraPropsController);
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
  });

  it('does not disable Save because of the metadata state for a metadata-independent operator', () => {
    renderWithProviders(
      <CommonPropertiesWrapper
        propertiesInfo={mockPropertiesInfo}
        canvasController={mockCanvasController}
        selectedOperator="branching"
        setIsDirty={mockSetIsDirty}
        onClose={mockOnClose}
      />,
      {
        preloadedState: {
          operators: {
            metadata: {},
            featureOptions: {},
            nodeFeatures: {},
            loading: true,
            featuresLoading: false,
            error: OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED,
          },
        },
      }
    );

    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({})),
      setSaveButtonDisable: vi.fn(),
    };

    getCallbacks().controllerHandler(mockElyraPropsController);
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
  });

  it('re-evaluates Save when the metadata arrives and the form replaces the loading state', () => {
    const { store } = renderWithProviders(
      <CommonPropertiesWrapper
        propertiesInfo={mockPropertiesInfo}
        canvasController={mockCanvasController}
        selectedOperator="chunker"
        setIsDirty={mockSetIsDirty}
        onClose={mockOnClose}
      />,
      {
        preloadedState: {
          operators: {
            metadata: {},
            featureOptions: {},
            nodeFeatures: {},
            loading: true,
            featuresLoading: false,
            error: null,
          },
        },
      }
    );

    const mockElyraPropsController = {
      getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({ chunk_size: 500 })),
      setSaveButtonDisable: vi.fn(),
    };
    getCallbacks().controllerHandler(mockElyraPropsController);
    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);

    act(() => {
      store.dispatch(setOperatorMetadata(mockOperatorMetadata));
    });

    expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
  });

  describe('operator with no registered panel (placeholder)', () => {
    const renderUnregistered = (readOnly: boolean): void => {
      renderWithProviders(
        <CommonPropertiesWrapper
          propertiesInfo={mockPropertiesInfo}
          canvasController={mockCanvasController}
          selectedOperator="unknown_operator"
          setIsDirty={mockSetIsDirty}
          onClose={mockOnClose}
          readOnly={readOnly}
        />,
        {
          preloadedState: {
            operators: {
              metadata: {},
              featureOptions: {},
              nodeFeatures: {},
              loading: false,
              featuresLoading: false,
              error: OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED,
            },
          },
        }
      );
    };

    it('does not disable Save because of the metadata state when the panel is editable', () => {
      renderUnregistered(false);

      const mockElyraPropsController = {
        getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({})),
        setSaveButtonDisable: vi.fn(),
      };

      getCallbacks().controllerHandler(mockElyraPropsController);
      expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
    });

    it('keeps Save disabled when readOnly is true', () => {
      renderUnregistered(true);

      const mockElyraPropsController = {
        getPropertyValues: vi.fn<() => Record<string, unknown>>(() => ({})),
        setSaveButtonDisable: vi.fn(),
      };

      getCallbacks().controllerHandler(mockElyraPropsController);
      expect(mockElyraPropsController.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
    });
  });
});
