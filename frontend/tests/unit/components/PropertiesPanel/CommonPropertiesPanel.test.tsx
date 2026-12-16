import { describe, it, expect, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { CommonPropertiesPanel } from '@/components/PropertiesPanel';

function makeController(overrides: Record<string, unknown> = {}) {
  return {
    getAppData: vi.fn(() => ({
      nodeId: 'node-1',
      pipelineFlow: {
        pipelines: [{ nodes: [{ id: 'node-1', op: 'chunker', app_data: { ui_data: { label: 'Chunker' } } }] }],
      },
      nodeFeatureMap: {},
      featuresLoading: false,
      operatorMetadata: {},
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

  it('renders read-only notice without fieldset disabled and keeps tabs interactive', () => {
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
});
