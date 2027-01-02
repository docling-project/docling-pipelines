import { describe, it, expect, vi } from 'vitest';
import { screen, fireEvent } from '@testing-library/react';
import { renderWithProviders } from '../../../../utils/renderWithProviders';
import { JsonTextArea } from '@/components/common/JsonTextArea';

describe('JsonTextArea', () => {
  it('renders a textarea with the given id', () => {
    renderWithProviders(<JsonTextArea id="my-json" labelText="Config" storedValue={null} onChange={vi.fn()} />);
    expect(document.getElementById('my-json')).not.toBeNull();
  });

  it('shows serialized storedValue when no raw edit is in progress', () => {
    renderWithProviders(
      <JsonTextArea
        id="cfg"
        labelText="Config"
        storedValue={{ key: 'val' }}
        onChange={vi.fn()}
      />
    );
    const ta = document.getElementById('cfg') as HTMLTextAreaElement;
    expect(ta.value).toContain('"key"');
    expect(ta.value).toContain('"val"');
  });

  it('is empty when storedValue is null', () => {
    renderWithProviders(<JsonTextArea id="cfg" labelText="Config" storedValue={null} onChange={vi.fn()} />);
    const ta = document.getElementById('cfg') as HTMLTextAreaElement;
    expect(ta.value).toBe('');
  });

  it('calls onChange with parsed object for valid JSON input', () => {
    const onChange = vi.fn();
    renderWithProviders(<JsonTextArea id="cfg" labelText="Config" storedValue={null} onChange={onChange} />);
    const ta = document.getElementById('cfg') as HTMLTextAreaElement;
    fireEvent.change(ta, { target: { value: '{"a":1}' } });
    expect(onChange).toHaveBeenCalledWith({ a: 1 });
  });

  it('calls onChange with null for empty input', () => {
    const onChange = vi.fn();
    renderWithProviders(<JsonTextArea id="cfg" labelText="Config" storedValue={{ a: 1 }} onChange={onChange} />);
    const ta = document.getElementById('cfg') as HTMLTextAreaElement;
    fireEvent.change(ta, { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith(null);
  });

  it('does not call onChange for invalid JSON', () => {
    const onChange = vi.fn();
    renderWithProviders(<JsonTextArea id="cfg" labelText="Config" storedValue={null} onChange={onChange} />);
    const ta = document.getElementById('cfg') as HTMLTextAreaElement;
    fireEvent.change(ta, { target: { value: 'not-json' } });
    expect(onChange).not.toHaveBeenCalled();
  });

  it('shows error message after blur with invalid JSON', () => {
    renderWithProviders(<JsonTextArea id="cfg" labelText="Config" storedValue={null} onChange={vi.fn()} />);
    const ta = document.getElementById('cfg') as HTMLTextAreaElement;
    fireEvent.change(ta, { target: { value: 'invalid' } });
    fireEvent.blur(ta);
    expect(screen.getByText('Must be a valid JSON object.')).toBeInTheDocument();
  });

  it('renders external invalid text when invalid prop is provided', () => {
    renderWithProviders(
      <JsonTextArea
        id="cfg"
        labelText="Config"
        storedValue={null}
        onChange={vi.fn()}
        invalid
        invalidText="Custom error message"
      />
    );
    expect(screen.getByText('Custom error message')).toBeInTheDocument();
  });

  it('applies placeholder when provided', () => {
    renderWithProviders(
      <JsonTextArea
        id="cfg"
        labelText="Config"
        storedValue={null}
        onChange={vi.fn()}
        placeholder='{"key": "value"}'
      />
    );
    const ta = document.getElementById('cfg') as HTMLTextAreaElement;
    expect(ta.placeholder).toBe('{"key": "value"}');
  });

  it('renders formatted read-only code block when readOnly is true and "-" when empty', () => {
    const onChange = vi.fn();
    const { rerender } = renderWithProviders(
      <JsonTextArea
        id="cfg-readonly"
        labelText="Config"
        storedValue={{ mode: 'fast' }}
        onChange={onChange}
        readOnly
      />
    );
    const el = document.getElementById('cfg-readonly');
    expect(el?.tagName).toBe('PRE');
    expect(el?.textContent).toContain('"mode": "fast"');
    expect(document.querySelector('textarea')).toBeNull();
    expect(onChange).not.toHaveBeenCalled();

    rerender(
      <JsonTextArea
        id="cfg-readonly"
        labelText="Config"
        storedValue={null}
        onChange={onChange}
        readOnly
      />
    );
    expect(document.getElementById('cfg-readonly')?.textContent).toBe('-');
  });

  it('masks raw sensitive values in readOnly mode while preserving vault:// references and non-sensitive fields', () => {
    renderWithProviders(
      <JsonTextArea
        id="cfg-secrets"
        labelText="Config"
        storedValue={{
          base_url: 'https://example.com',
          endpoint_with_creds: 'https://user:pass@example.com/api', // pragma: allowlist secret
          max_tokens: 512,
          token_limit: 2048,
          api_key: 'sk-raw-secret-123', // pragma: allowlist secret
          clientSecret: 'camel-secret-123', // pragma: allowlist secret
          Authorization: 'Bearer raw-bearer-token', // pragma: allowlist secret
          token: 'vault://providers/openai/token',
          credentials: {
            value: 'hunter2', // pragma: allowlist secret
          },
          nested: {
            client_secret: 'raw-client-secret', // pragma: allowlist secret
            password: '',
          },
        }}
        onChange={vi.fn()}
        readOnly
      />
    );

    const pre = document.getElementById('cfg-secrets');
    expect(pre?.tagName).toBe('PRE');
    expect(pre?.textContent).toContain('"base_url": "https://example.com"');
    expect(pre?.textContent).toContain('"endpoint_with_creds": "https://••••••••@example.com/api"');
    expect(pre?.textContent).toContain('"max_tokens": 512');
    expect(pre?.textContent).toContain('"token_limit": 2048');
    expect(pre?.textContent).toContain('"api_key": "••••••••"');
    expect(pre?.textContent).toContain('"clientSecret": "••••••••"');
    expect(pre?.textContent).toContain('"Authorization": "••••••••"');
    expect(pre?.textContent).toContain('"token": "vault://providers/openai/token"');
    expect(pre?.textContent).toContain('"value": "••••••••"');
    expect(pre?.textContent).toContain('"client_secret": "••••••••"');
    expect(pre?.textContent).toContain('"password": ""');
    expect(pre?.textContent).not.toContain('sk-raw-secret-123');
    expect(pre?.textContent).not.toContain('camel-secret-123');
    expect(pre?.textContent).not.toContain('raw-bearer-token');
    expect(pre?.textContent).not.toContain('hunter2');
    expect(pre?.textContent).not.toContain('raw-client-secret');
    expect(pre?.textContent).not.toContain('user:pass');
  });
});
