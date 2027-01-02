import { describe, it, expect, vi } from 'vitest';
import { screen, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { ListInput } from '@/components/common/ListInput';
import { renderWithProviders } from '../../../../utils/renderWithProviders';

function renderListInput(props: Partial<Parameters<typeof ListInput>[0]> = {}) {
  const defaultProps = {
    id: 'list-input-test',
    labelText: 'Paths',
    tableTitle: 'Added paths',
    items: [],
    onChange: vi.fn(),
    ...props,
  };
  return renderWithProviders(<ListInput {...defaultProps} />);
}

describe('ListInput', () => {
  it('renders committed items in a table', () => {
    renderListInput({ items: ['/a', '/b'] });
    expect(screen.getByText('Added paths')).toBeDefined();
    expect(screen.getByText('/a')).toBeDefined();
    expect(screen.getByText('/b')).toBeDefined();
  });

  it('does not render the table when there are no items', () => {
    renderListInput();
    expect(screen.queryByText('Added paths')).toBeNull();
  });

  it('Add button is always visible and disabled while input is empty', () => {
    renderListInput();
    const add = screen.getByRole('button', { name: /add/i });
    expect(add).toHaveProperty('disabled', true);
  });

  it('clicking Add commits the typed text', async () => {
    const onChange = vi.fn();
    renderListInput({ items: ['/existing'], onChange });
    await userEvent.type(screen.getByRole('textbox'), '/data/documents');
    await userEvent.click(screen.getByRole('button', { name: /add/i }));
    expect(onChange).toHaveBeenCalledWith(['/existing', '/data/documents']);
    expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('');
  });

  it('Enter commits the typed text', async () => {
    const onChange = vi.fn();
    renderListInput({ onChange });
    await userEvent.type(screen.getByRole('textbox'), '/x{Enter}');
    expect(onChange).toHaveBeenCalledWith(['/x']);
  });

  it('comma commits the typed text', async () => {
    const onChange = vi.fn();
    renderListInput({ onChange });
    await userEvent.type(screen.getByRole('textbox'), '/y,');
    expect(onChange).toHaveBeenCalledWith(['/y']);
  });

  it('blur does NOT commit and keeps the pending text', async () => {
    const onChange = vi.fn();
    renderListInput({ onChange });
    const input = screen.getByRole('textbox') as HTMLInputElement;
    await userEvent.type(input, '/data/documents');
    fireEvent.blur(input);
    expect(onChange).not.toHaveBeenCalled();
    expect(input.value).toBe('/data/documents');
    await userEvent.type(input, '/file.pdf');
    await userEvent.click(screen.getByRole('button', { name: /add/i }));
    expect(onChange).toHaveBeenCalledWith(['/data/documents/file.pdf']);
  });

  it('duplicate value is not added, input is flagged invalid and text is kept', async () => {
    const onChange = vi.fn();
    renderListInput({ items: ['/dupe'], onChange });
    const input = screen.getByRole('textbox') as HTMLInputElement;
    await userEvent.type(input, '/dupe{Enter}');
    expect(onChange).not.toHaveBeenCalled();
    expect(input.value).toBe('/dupe');
    expect(input.getAttribute('aria-invalid')).toBe('true');
    expect(screen.getByText('"/dupe" has already been added.')).toBeDefined();
    // Editing clears the invalid state
    await userEvent.type(input, 'x');
    expect(input.getAttribute('aria-invalid')).not.toBe('true');
  });

  it('remove button removes the item', async () => {
    const onChange = vi.fn();
    renderListInput({ items: ['/a', '/b'], onChange });
    await userEvent.click(screen.getAllByRole('button', { name: 'Remove' })[0] as HTMLElement);
    expect(onChange).toHaveBeenCalledWith(['/b']);
  });

  it('paginates when more than 5 items', () => {
    renderListInput({ items: ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'] });
    expect(screen.queryByText('a6')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /next page/i }));
    expect(screen.getByText('a6')).toBeDefined();
    expect(screen.queryByText('a1')).toBeNull();
  });

  it('jumps to the page containing a newly added item', async () => {
    const items = ['a1', 'a2', 'a3', 'a4', 'a5'];
    const Harness = () => {
      const [list, setList] = React.useState(items);
      return <ListInput id="h" labelText="Paths" tableTitle="Added paths" items={list} onChange={setList} />;
    };
    renderWithProviders(<Harness />);
    await userEvent.type(screen.getByRole('textbox'), 'a6{Enter}');
    expect(screen.getByText('a6')).toBeDefined();
    expect(screen.queryByText('a1')).toBeNull();
  });

  it('rejects candidate when validateItem returns an error and clears error on edit', async () => {
    const onChange = vi.fn();
    const validateItem = vi.fn((val: string) =>
      val !== val.trim() ? 'No leading or trailing spaces.' : null
    );
    renderListInput({ onChange, trimOnCommit: false, validateItem });
    const input = screen.getByRole('textbox') as HTMLInputElement;
    await userEvent.type(input, ' padded{Enter}');
    expect(onChange).not.toHaveBeenCalled();
    expect(input.value).toBe(' padded');
    expect(input.getAttribute('aria-invalid')).toBe('true');
    expect(screen.getByText('No leading or trailing spaces.')).toBeDefined();
    await userEvent.type(input, 'x');
    expect(input.getAttribute('aria-invalid')).not.toBe('true');
  });

  it('treats comma as literal text when commitOnComma is false', async () => {
    const onChange = vi.fn();
    renderListInput({ onChange, commitOnComma: false, trimOnCommit: false });
    const input = screen.getByRole('textbox') as HTMLInputElement;
    await userEvent.type(input, 'Smith, Jr.{Enter}');
    expect(onChange).toHaveBeenCalledWith(['Smith, Jr.']);
  });

  it('disables input and Add button at maxItems while keeping Remove buttons enabled', async () => {
    const onChange = vi.fn();
    renderListInput({
      items: ['one', 'two'],
      onChange,
      maxItems: 2,
      maxItemsHelperText: 'Capacity reached',
    });
    expect(screen.getByRole('textbox')).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: /add/i })).toHaveProperty('disabled', true);
    expect(screen.getByText('Capacity reached')).toBeDefined();

    const removeButtons = screen.getAllByRole('button', { name: 'Remove' });
    expect(removeButtons[0]).toHaveProperty('disabled', false);
    await userEvent.click(removeButtons[0] as HTMLElement);
    expect(onChange).toHaveBeenCalledWith(['two']);
  });

  it('disables input, Add button, and Remove buttons when disabled is true', () => {
    renderListInput({ items: ['one'], disabled: true });
    expect(screen.getByRole('textbox')).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: /add/i })).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: 'Remove' })).toHaveProperty('disabled', true);
  });

  it('moves focus to the first Remove button when committing the final allowed item', async () => {
    const Harness = (): React.JSX.Element => {
      const [list, setList] = React.useState(['one']);
      return (
        <ListInput
          id="cap-focus"
          labelText="Items"
          tableTitle="Added items"
          items={list}
          onChange={setList}
          maxItems={2}
          maxItemsHelperText="Max reached"
        />
      );
    };
    renderWithProviders(<Harness />);
    const input = screen.getByRole('textbox');
    await userEvent.type(input, 'two{Enter}');

    const removeButtons = screen.getAllByRole('button', { name: 'Remove' });
    expect(document.activeElement).toBe(removeButtons[0]);
  });

  it('renders malformed non-string entries safely without throwing', () => {
    renderListInput({ items: [{ bad: 1 } as unknown as string] });
    expect(screen.getByText('{"bad":1}')).toBeDefined();
  });

  it('disabled locks input, Add, and row Remove buttons while keeping pagination interactive', () => {
    const onChange = vi.fn();
    renderListInput({
      items: ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'],
      onChange,
      disabled: true,
    });

    const input = screen.getByRole('textbox') as HTMLInputElement;
    expect(input.disabled).toBe(true);
    expect(screen.getByRole('button', { name: /add/i })).toHaveProperty('disabled', true);
    for (const btn of screen.getAllByRole('button', { name: 'Remove' })) {
      expect(btn).toHaveProperty('disabled', true);
    }

    fireEvent.change(input, { target: { value: 'a7' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onChange).not.toHaveBeenCalled();

    // Pagination stays interactive in disabled mode
    expect(screen.queryByText('a6')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /next page/i }));
    expect(screen.getByText('a6')).toBeDefined();
    expect(screen.queryByText('a1')).toBeNull();
  });

  it('readOnly hides input, Add, and Remove buttons while keeping table pagination interactive', () => {
    renderListInput({
      items: ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'],
      readOnly: true,
    });

    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /add/i })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();
    expect(screen.getByText('a1')).toBeDefined();
    expect(screen.queryByText('a6')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /next page/i }));
    expect(screen.getByText('a6')).toBeDefined();
  });

  it('readOnly renders "-" when items is empty', () => {
    renderListInput({ items: [], readOnly: true });
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.getByText('-')).toBeDefined();
  });

  it('readOnly redacts URL credentials and masks sensitive fields in object items', () => {
    renderListInput({
      items: [
        'https://user:pass@storage.example.com/bucket', // pragma: allowlist secret
        { endpoint: 'https://example.com', apiKey: 'raw-key-123' } as unknown as string, // pragma: allowlist secret
      ],
      readOnly: true,
    });

    expect(screen.getByText('https://••••••••@storage.example.com/bucket')).toBeDefined();
    expect(screen.getByText('{"endpoint":"https://example.com","apiKey":"••••••••"}')).toBeDefined();
    expect(document.body.textContent).not.toContain('user:pass');
    expect(document.body.textContent).not.toContain('raw-key-123');
  });
});
