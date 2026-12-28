import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { DocumentLibraries } from '@/pages/DocumentLibraries';
import { documentSetFixture, libraryFixture } from '../../../mocks/fixtures/documentAssets.fixture';
import { renderWithProviders } from '../../../utils/renderWithProviders';

const api = vi.hoisted(() => ({
  createDocumentLibrary: vi.fn(),
  getAllDocumentLibraries: vi.fn(),
  getAllDocumentSets: vi.fn(),
}));
vi.mock('@/services/api', async (importOriginal) => ({ ...(await importOriginal<object>()), ...api }));

const renderPage = (): void => {
  renderWithProviders(
    <Routes>
      <Route path="/document-libraries" element={<DocumentLibraries />} />
      <Route path="/document-libraries/:id" element={<p>Library page</p>} />
    </Routes>,
    { initialEntries: ['/document-libraries'] }
  );
};

describe('DocumentLibraries', () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.getAllDocumentLibraries.mockResolvedValue([libraryFixture({ tags: ['service'], document_set_ids: ['a', 'b'] })]);
    api.getAllDocumentSets.mockResolvedValue([documentSetFixture({ metadata: { tags: ['turbine'] } })]);
  });

  it('lists libraries and document sets with links to their pages', async () => {
    renderPage();
    expect(await screen.findByRole('link', { name: 'wind_farm' })).toHaveAttribute('href', '/document-libraries/lib-1');
    expect(screen.getByText('service')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: 'Document sets' }));
    expect(screen.getByRole('link', { name: 'logs' })).toHaveAttribute('href', '/document-sets/set-1');
    expect(screen.getByText('turbine')).toBeInTheDocument();
  });

  it('explains what a library is when there is none', async () => {
    api.getAllDocumentLibraries.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText(/A library groups document sets/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New library' })).toBeEnabled();
  });

  it('offers to try again when a list cannot be loaded', async () => {
    api.getAllDocumentLibraries.mockRejectedValueOnce(new Error('down'));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('link', { name: 'wind_farm' })).toBeInTheDocument();
  });

  it('checks the name, sends only what was entered and opens the new library', async () => {
    api.createDocumentLibrary.mockResolvedValue(libraryFixture({ library_id: 'lib-2' }));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'New library' }));
    const create = screen.getByRole('button', { name: 'Create' });
    const name = screen.getByLabelText('Name');

    for (const invalid of ['ab', '1abc', 'a-bc']) {
      await userEvent.clear(name);
      await userEvent.type(name, invalid);
      expect(create).toBeDisabled();
    }
    await userEvent.clear(name);
    await userEvent.type(name, ' turbine docs ');
    await userEvent.click(create);

    expect(api.createDocumentLibrary).toHaveBeenCalledWith({ name: 'turbine docs' });
    expect(await screen.findByText('Library page')).toBeInTheDocument();
  });

  it('stays open with the entries and the message of the API when the name is taken', async () => {
    api.createDocumentLibrary.mockRejectedValue({
      response: { status: 409, data: { errors: [{ code: 'x', message: 'That name is taken' }] } },
    });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'New library' }));
    await userEvent.type(screen.getByLabelText('Name'), 'wind_farm');
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));

    await waitFor(() => { expect(screen.getByText('That name is taken')).toBeInTheDocument(); });
    expect(screen.getByLabelText('Name')).toHaveValue('wind_farm');
  });
});
