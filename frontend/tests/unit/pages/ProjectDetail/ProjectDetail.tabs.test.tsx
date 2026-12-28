import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { ProjectDetail } from '@/pages/ProjectDetail';
import type { Project } from '@/types';
import { documentSetFixture, libraryFixture } from '../../../mocks/fixtures/documentAssets.fixture';
import { renderWithProviders } from '../../../utils/renderWithProviders';

const api = vi.hoisted(() => ({
  createDocumentLibrary: vi.fn(),
  getFlowsByProjectId: vi.fn(),
  getProjectDocumentLibraries: vi.fn(),
  getProjectDocumentSets: vi.fn(),
}));
vi.mock('@/services/api', async (importOriginal) => ({ ...(await importOriginal<object>()), ...api }));

const project: Project = {
  id: 'p1',
  name: 'Wind farm',
  description: '',
  tags: [],
  flowCount: 5,
  createdOn: '2026-01-01T00:00:00Z',
  modifiedOn: '2026-06-01T00:00:00Z',
} as unknown as Project;

function Address(): React.JSX.Element {
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <p data-testid="address">{pathname + search}</p>
      <button type="button" onClick={() => { void navigate(-1); }}>Back</button>
    </>
  );
}

const renderPage = (search = ''): void => {
  renderWithProviders(
    <>
      <Address />
      <Routes>
        <Route path="/projects" element={<p>All projects</p>} />
        <Route path="/projects/:project_id" element={<ProjectDetail />} />
        <Route path="/projects/:project_id/*" element={<p>Asset page</p>} />
      </Routes>
    </>,
    {
      initialEntries: ['/projects', `/projects/p1${search}`],
      preloadedState: { projects: { items: { p1: project }, loading: false, error: null, selectedProjectId: null } },
    }
  );
};

const openTab = (name: string): Promise<void> => userEvent.click(screen.getByRole('tab', { name }));
// The closed dialog for new flows has a field with the same label.
const nameInput = (): HTMLElement =>
  within(screen.getByRole('dialog', { name: 'Create a document library' })).getByLabelText('Name');
const selectedTab = (): string | null => screen.getByRole('tab', { selected: true }).textContent;

describe('ProjectDetail tabs', () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.getFlowsByProjectId.mockResolvedValue({ data: { flows: [] } });
    api.getProjectDocumentLibraries.mockResolvedValue([libraryFixture({ tags: ['service'], document_set_ids: ['a', 'b'] })]);
    api.getProjectDocumentSets.mockResolvedValue([documentSetFixture({ metadata: { tags: ['turbine'] } })]);
  });

  it.each(['', '?tab=unknown'])('opens the flows for the address "%s" and loads nothing else', async (search) => {
    renderPage(search);
    expect(await screen.findAllByText('No flows created')).not.toHaveLength(0);
    expect(selectedTab()).toBe('Flows');
    expect(api.getProjectDocumentSets).not.toHaveBeenCalled();
    expect(api.getProjectDocumentLibraries).not.toHaveBeenCalled();
  });

  it('opens the tab of the address, loads only that and keeps the flow count of the project', async () => {
    renderPage('?tab=document-libraries');
    expect(await screen.findByRole('link', { name: 'wind_farm' }))
      .toHaveAttribute('href', '/projects/p1/document-libraries/lib-1');
    expect(selectedTab()).toBe('Document libraries');
    expect(screen.getByText('service')).toBeInTheDocument();
    expect(api.getProjectDocumentLibraries).toHaveBeenCalledWith('p1');
    expect(api.getProjectDocumentSets).not.toHaveBeenCalled();
    expect(api.getFlowsByProjectId).not.toHaveBeenCalled();
    expect(screen.getByText('Flows:', { exact: false })).toHaveTextContent('Flows: 5');
  });

  it('puts the tab in the address, returns to it from a set and leaves the project in one step', async () => {
    renderPage();
    await openTab('Document sets');
    expect(screen.getByTestId('address')).toHaveTextContent('/projects/p1?tab=document-sets');
    expect(screen.getByText('turbine')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('link', { name: 'logs' }));
    expect(screen.getByTestId('address')).toHaveTextContent('/projects/p1/document-sets/set-1');
    await userEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(selectedTab()).toBe('Document sets');
    await userEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByText('All projects')).toBeInTheDocument();
  });

  it('loads a tab once and keeps its search', async () => {
    renderPage('?tab=document-sets');
    await userEvent.type(await screen.findByPlaceholderText('Find document set'), 'log');
    await openTab('Flows');
    await openTab('Document sets');
    expect(screen.getByPlaceholderText('Find document set')).toHaveValue('log');
    expect(api.getProjectDocumentSets).toHaveBeenCalledTimes(1);
  });

  it('moves the focus with the arrow keys and opens a tab with Enter', async () => {
    renderPage('?tab=document-libraries');
    await screen.findByRole('link', { name: 'wind_farm' });
    screen.getByRole('tab', { name: 'Document libraries' }).focus();
    await userEvent.keyboard('{ArrowLeft}');
    expect(screen.getByRole('tab', { name: 'Document sets' })).toHaveFocus();
    expect(api.getProjectDocumentSets).not.toHaveBeenCalled();
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByRole('link', { name: 'logs' })).toBeInTheDocument();
  });

  it('says where document sets come from when there is none', async () => {
    api.getProjectDocumentSets.mockResolvedValue([]);
    renderPage('?tab=document-sets');
    expect(await screen.findByText(/A flow with a Document Set operator creates them/)).toBeInTheDocument();
  });

  it('explains what a library is when there is none', async () => {
    api.getProjectDocumentLibraries.mockResolvedValue([]);
    renderPage('?tab=document-libraries');
    expect(await screen.findByText(/A library groups document sets/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New library' })).toBeEnabled();
  });

  it('offers to try again when a list cannot be loaded', async () => {
    api.getProjectDocumentLibraries.mockRejectedValueOnce(new Error('down'));
    renderPage('?tab=document-libraries');
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('link', { name: 'wind_farm' })).toBeInTheDocument();
  });

  it('checks the name, creates the library in the project and opens it', async () => {
    api.createDocumentLibrary.mockResolvedValue(libraryFixture({ library_id: 'lib-2' }));
    renderPage('?tab=document-libraries');
    await userEvent.click(await screen.findByRole('button', { name: 'New library' }));
    const create = screen.getByRole('button', { name: 'Create' });
    const name = nameInput();

    for (const invalid of ['ab', '1abc', 'a-bc']) {
      await userEvent.clear(name);
      await userEvent.type(name, invalid);
      expect(create).toBeDisabled();
    }
    await userEvent.clear(name);
    await userEvent.type(name, ' turbine docs ');
    await userEvent.click(create);

    expect(api.createDocumentLibrary).toHaveBeenCalledWith({ container_id: 'p1', name: 'turbine docs' });
    await waitFor(() => {
      expect(screen.getByTestId('address')).toHaveTextContent('/projects/p1/document-libraries/lib-2');
    });
  });

  it('stays open with the entries and the message of the API when the name is taken', async () => {
    api.createDocumentLibrary.mockRejectedValue({
      response: { status: 409, data: { errors: [{ code: 'x', message: 'That name is taken' }] } },
    });
    renderPage('?tab=document-libraries');
    await userEvent.click(await screen.findByRole('button', { name: 'New library' }));
    await userEvent.type(nameInput(), 'wind_farm');
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));

    await waitFor(() => { expect(screen.getByText('That name is taken')).toBeInTheDocument(); });
    expect(nameInput()).toHaveValue('wind_farm');
  });
});
