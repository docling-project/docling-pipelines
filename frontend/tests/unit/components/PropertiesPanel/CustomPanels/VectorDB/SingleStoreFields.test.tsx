import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent } from '@testing-library/react';
import { renderWithProviders } from '../../../../../utils/renderWithProviders';
import {
  SingleStoreAuthFields,
  SingleStoreConnectionFields,
} from '@/components/PropertiesPanel/CustomPanels/VectorDB/providers/singlestore';

const onChange = vi.fn();

const openDropdown = (name: RegExp): void => {
  fireEvent.click(screen.getByRole('combobox', { name }));
};

describe('SingleStoreConnectionFields', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('renders every connection control with the backend defaults', () => {
    renderWithProviders(<SingleStoreConnectionFields config={{}} errors={{}} onChange={onChange} />);

    expect(screen.getByLabelText('Host')).toHaveValue('localhost');
    expect(screen.getByLabelText('Port')).toHaveValue('3306');
    expect(screen.getByLabelText('Database')).toHaveValue('');
    expect(screen.getByLabelText('Table name')).toHaveValue('');
    expect(screen.getByRole('combobox', { name: /ssl mode/i })).toHaveTextContent('Require (encrypt only)');
    expect(screen.getByLabelText('CA bundle path')).toHaveValue('');
  });

  it('offers the four SSL modes', () => {
    renderWithProviders(<SingleStoreConnectionFields config={{}} errors={{}} onChange={onChange} />);

    openDropdown(/ssl mode/i);

    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
      'Disable (no encryption)',
      'Require (encrypt only)',
      'Verify CA',
      'Verify identity',
    ]);
  });

  it('writes the selected SSL mode value and keeps other keys', () => {
    renderWithProviders(
      <SingleStoreConnectionFields config={{ database: 'docs' }} errors={{}} onChange={onChange} />
    );

    openDropdown(/ssl mode/i);
    fireEvent.click(screen.getByRole('option', { name: 'Verify CA' }));

    expect(onChange).toHaveBeenCalledWith({ database: 'docs', ssl_mode: 'verify_ca' });
  });

  it('writes the port as a number and leaves non-numeric text for validation', () => {
    renderWithProviders(<SingleStoreConnectionFields config={{}} errors={{}} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText('Port'), { target: { value: '3307' } });
    fireEvent.change(screen.getByLabelText('Port'), { target: { value: '33x' } });

    expect(onChange).toHaveBeenNthCalledWith(1, { port: 3307 });
    expect(onChange).toHaveBeenNthCalledWith(2, { port: '33x' });
  });

  it('writes database and table name edits', () => {
    renderWithProviders(<SingleStoreConnectionFields config={{}} errors={{}} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText('Database'), { target: { value: 'docs' } });
    fireEvent.change(screen.getByLabelText('Table name'), { target: { value: 'chunks' } });

    expect(onChange).toHaveBeenNthCalledWith(1, { database: 'docs' });
    expect(onChange).toHaveBeenNthCalledWith(2, { table_name: 'chunks' });
  });

  it('removes ssl_ca when the path is cleared', () => {
    renderWithProviders(
      <SingleStoreConnectionFields config={{ database: 'docs', ssl_ca: '/ca.pem' }} errors={{}} onChange={onChange} />
    );

    fireEvent.change(screen.getByLabelText('CA bundle path'), { target: { value: '' } });

    expect(onChange).toHaveBeenCalledWith({ database: 'docs' });
  });

  it('shows localized error text on the invalid controls with accessible descriptions', () => {
    renderWithProviders(
      <SingleStoreConnectionFields
        config={{}}
        errors={{
          database: 'required',
          table_name: 'identifier_invalid',
          port: 'port_range',
          ssl_mode: 'password_requires_tls',
        }}
        onChange={onChange}
      />
    );

    expect(screen.getByLabelText('Database')).toHaveAttribute('data-invalid', 'true');
    expect(screen.getByText('This field is required')).toBeInTheDocument();
    expect(screen.getByText(/up to 64 letters/i)).toBeInTheDocument();
    expect(screen.getByText('Enter a port from 1 to 65535')).toBeInTheDocument();
    expect(screen.getByText(/Encryption must be on when a password is set/)).toBeInTheDocument();
  });
});

describe('SingleStoreAuthFields', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('renders the user with its default and the password control', () => {
    renderWithProviders(<SingleStoreAuthFields config={{}} errors={{}} onChange={onChange} />);

    expect(screen.getByLabelText('Username')).toHaveValue('root');
    expect(document.getElementById('singlestore-password')).toBeInTheDocument();
  });

  it('writes a user edit', () => {
    renderWithProviders(<SingleStoreAuthFields config={{ database: 'docs' }} errors={{}} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'admin' } });

    expect(onChange).toHaveBeenCalledWith({ database: 'docs', user: 'admin' });
  });

  it('repeats the plaintext-credentials error next to the password', () => {
    renderWithProviders(
      <SingleStoreAuthFields
        config={{ ssl_mode: 'disable', password: 'secret' }}  // pragma: allowlist secret
        errors={{ ssl_mode: 'password_requires_tls' }}
        onChange={onChange}
      />
    );

    expect(screen.getByText(/Encryption must be on when a password is set/)).toBeInTheDocument();
  });
});
