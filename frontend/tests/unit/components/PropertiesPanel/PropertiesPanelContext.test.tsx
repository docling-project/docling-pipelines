import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import {
  PropertiesPanelProvider,
  usePropertiesPanelReadOnly,
} from '@/components/PropertiesPanel/PropertiesPanelContext';
import type { ElyraController } from '@/types';

function Probe({ controller }: { controller?: ElyraController }) {
  const { readOnly, readOnlyReason } = usePropertiesPanelReadOnly(controller);
  return (
    <div>
      <span data-testid="read-only">{String(readOnly)}</span>
      <span data-testid="reason">{readOnlyReason ?? 'none'}</span>
    </div>
  );
}

describe('PropertiesPanelContext', () => {
  it('provides readOnly and readOnlyReason via PropertiesPanelProvider', () => {
    render(
      <PropertiesPanelProvider readOnly readOnlyReason="You need the editor role to do this">
        <Probe />
      </PropertiesPanelProvider>
    );

    expect(screen.getByTestId('read-only').textContent).toBe('true');
    expect(screen.getByTestId('reason').textContent).toBe('You need the editor role to do this');
  });

  it('falls back to controller.getAppData() when rendered outside a provider', () => {
    const controller: ElyraController = {
      getAppData: vi.fn(() => ({
        readOnly: true,
        readOnlyReason: 'Only the owner or an administrator can change this',
      })),
      getPropertyValue: vi.fn(),
      updatePropertyValue: vi.fn(),
      setSaveButtonDisable: vi.fn(),
    };

    render(<Probe controller={controller} />);

    expect(screen.getByTestId('read-only').textContent).toBe('true');
    expect(screen.getByTestId('reason').textContent).toBe(
      'Only the owner or an administrator can change this'
    );
  });

  it('defaults to editable with null reason when neither provider nor controller sets readOnly', () => {
    render(<Probe />);

    expect(screen.getByTestId('read-only').textContent).toBe('false');
    expect(screen.getByTestId('reason').textContent).toBe('none');
  });
});
