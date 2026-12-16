import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ReadOnlyFieldValue } from '@/components/PropertiesPanel/CustomPanels/shared/ReadOnlyFieldValue';

describe('ReadOnlyFieldValue', () => {
  it('renders plain text value', () => {
    render(<ReadOnlyFieldValue id="ro-text" value="watsonx.ai" />);
    const el = document.getElementById('ro-text');
    expect(el?.textContent).toBe('watsonx.ai');
    expect(el?.getAttribute('data-readonly-value')).toBe('text');
  });

  it('renders numeric values including 0', () => {
    render(<ReadOnlyFieldValue id="ro-zero" value={0} />);
    expect(document.getElementById('ro-zero')?.textContent).toBe('0');
  });

  it('renders "-" for empty, null, undefined, or empty array values', () => {
    const { rerender } = render(<ReadOnlyFieldValue id="ro-empty" value="" />);
    expect(document.getElementById('ro-empty')?.textContent).toBe('-');
    expect(document.getElementById('ro-empty')?.getAttribute('data-readonly-value')).toBe('empty');

    rerender(<ReadOnlyFieldValue id="ro-empty" value={null} />);
    expect(document.getElementById('ro-empty')?.textContent).toBe('-');

    rerender(<ReadOnlyFieldValue id="ro-empty" value={undefined} />);
    expect(document.getElementById('ro-empty')?.textContent).toBe('-');

    rerender(<ReadOnlyFieldValue id="ro-empty" value={[]} />);
    expect(document.getElementById('ro-empty')?.textContent).toBe('-');
  });

  it('joins array values with commas', () => {
    render(<ReadOnlyFieldValue id="ro-arr" value={['pdf', 'docx', 'txt']} />);
    expect(screen.getByText('pdf, docx, txt')).toBeDefined();
  });

  it('renders formatted code block in a <pre> element when code is true', () => {
    render(<ReadOnlyFieldValue id="ro-code" value={'{\n  "a": 1\n}'} code />);
    const el = document.getElementById('ro-code');
    expect(el?.tagName).toBe('PRE');
    expect(el?.getAttribute('data-readonly-value')).toBe('code');
    expect(el?.textContent).toContain('"a": 1');
  });
});
