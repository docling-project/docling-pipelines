import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { Breadcrumb } from '@/components';
import { BreadcrumbActionsContext } from '@/contexts';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { useMemo, useState, type ReactNode } from 'react';
import { documentSetFixture, libraryFixture, librarySetFixture } from '../../../mocks/fixtures/documentAssets.fixture';
import { authStateFixture } from '../../../mocks/fixtures/store.fixture';
import { renderWithProviders } from '../../../utils/renderWithProviders';

const api = vi.hoisted(() => ({
  addSetsToLibrary: vi.fn(),
  getDocumentLibrary: vi.fn(),
  getLibraryDocumentSets: vi.fn(),
  getProject: vi.fn(),
  getProjectDocumentSets: vi.fn(),
  patchDocumentLibrary: vi.fn(),
  removeSetsFromLibrary: vi.fn(),
}));
vi.mock('@/services/api', async (importOriginal) => ({ ...(await importOriginal<object>()), ...api }));
vi.mock('@/components/LibraryChat', () => ({ LibraryChat: () => <p>Chat of the library</p> }));
// jsdom has no SVG layout. The data that the chart gets is what matters here.
vi.mock('@carbon/charts-react', () => ({
  CirclePackChart: ({ data }: { data: Array<{ name: string }> }) => (
    <p data-testid="chart">{data.map(({ name }) => name).join(',')}</p>
  ),
}));

const apiError = (status: number, message: string): unknown =>
  ({ response: { status, data: { errors: [{ code: 'x', message }] } } });

function Frame({ children }: { readonly children: ReactNode }): React.JSX.Element {
  const [actions, setActions] = useState<ReactNode>(null);
  const value = useMemo(() => ({ actions, setActions }), [actions]);
  return <BreadcrumbActionsContext.Provider value={value as never}>{children}</BreadcrumbActionsContext.Provider>;
}

const renderPage = (preloadedState = {}): void => {
  renderWithProviders(
    <Frame>
      <Breadcrumb />
      <Routes><Route path="/projects/:project_id/document-libraries/:library_id" element={<DocumentLibrary />} /></Routes>
    </Frame>,
    { initialEntries: ['/projects/p1/document-libraries/lib-1'], preloadedState }
  );
};

const panel = (): HTMLElement => screen.getByRole('complementary', { name: 'About this asset' });
const setWideScreen = (wide: boolean): void => {
  vi.mocked(window.matchMedia).mockImplementation((query) => ({
    matches: wide, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
  }) as unknown as MediaQueryList);
};

describe('DocumentLibrary', () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    setWideScreen(true);
    api.getDocumentLibrary.mockResolvedValue(libraryFixture());
    api.getLibraryDocumentSets.mockResolvedValue([
      librarySetFixture(),
      librarySetFixture({ id: 'set-2', name: 'bulletins', documents: { count: 0 }, propagate_source_acls: true }),
    ]);
    api.getProject.mockResolvedValue({ data: { project_id: 'p1', name: 'Energy' } });
    api.getProjectDocumentSets.mockResolvedValue([
      documentSetFixture(),
      documentSetFixture({ id: 'set-2', name: 'bulletins', total_size_bytes: 1024 }),
      documentSetFixture({ id: 'set-3', name: 'manuals' }),
      documentSetFixture({ id: 'set-4', name: 'parts' }),
    ]);
  });

  it('shows the details, the sum of the sizes and an unknown access state', async () => {
    renderPage();
    expect(await screen.findByRole('link', { name: 'logs' })).toHaveAttribute('href', '/projects/p1/document-sets/set-1');
    expect(screen.getByText('No purpose added yet.')).toBeInTheDocument();
    expect(screen.getByText('No final size added yet.')).toBeInTheDocument();
    expect(within(panel()).getByText('2 KB')).toBeInTheDocument();
    expect(within(panel()).getByText('dana')).toBeInTheDocument();
    expect(within(screen.getByRole('row', { name: /logs/ })).getByText('Unknown')).toBeInTheDocument();
    expect(within(screen.getByRole('row', { name: /bulletins/ })).getByText('Enabled')).toBeInTheDocument();
    expect(screen.getByTestId('chart')).toHaveTextContent(/^logs$/);
  });

  it('offers the sets of the project and names it in the breadcrumb', async () => {
    renderPage();
    expect(await screen.findByRole('link', { name: 'Energy' })).toHaveAttribute('href', '/projects/p1?tab=document-libraries');
    expect(api.getProjectDocumentSets).toHaveBeenCalledWith('p1');
  });

  it('shows no total size when a set of another project is in the library', async () => {
    api.getProjectDocumentSets.mockResolvedValue([documentSetFixture()]);
    renderPage();
    expect(await screen.findByRole('link', { name: 'bulletins' })).toBeInTheDocument();
    expect(within(panel()).queryByText('1 KB')).not.toBeInTheDocument();
    expect(within(panel()).getByText('–')).toBeInTheDocument();
  });

  it('charts the ten largest sets and lists all', async () => {
    api.getLibraryDocumentSets.mockResolvedValue(Array.from({ length: 12 }, (_, index) =>
      librarySetFixture({ id: `s${index}`, name: `set_${index}`, documents: { count: index + 1 } })));
    renderPage();
    const chart = await screen.findByTestId('chart');
    expect(chart.textContent?.split(',')).toEqual(Array.from({ length: 10 }, (_, index) => `set_${11 - index}`));
    expect(screen.getByText(/of 12 items/)).toBeInTheDocument();
  });

  it('leaves the chart out when no set has documents', async () => {
    api.getLibraryDocumentSets.mockResolvedValue([librarySetFixture({ documents: null })]);
    renderPage();
    await screen.findByRole('link', { name: 'logs' });
    expect(screen.queryByTestId('chart')).not.toBeInTheDocument();
  });

  it('keeps the old value and the entry when the API rejects a purpose, then saves', async () => {
    api.patchDocumentLibrary
      .mockRejectedValueOnce(apiError(400, 'Not allowed'))
      .mockResolvedValueOnce(libraryFixture({ purpose: 'Repairs' }));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Add purpose' }));
    await userEvent.type(screen.getByLabelText('Purpose'), 'Repairs');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('Not allowed')).toBeInTheDocument();
    expect(screen.getByLabelText('Purpose')).toHaveValue('Repairs');
    expect(screen.getByText('No purpose added yet.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('button', { name: 'Edit purpose' })).toBeInTheDocument();
    expect(api.patchDocumentLibrary).toHaveBeenLastCalledWith('lib-1', { purpose: 'Repairs' });
  });

  it('adds two sets with one request and lists only sets outside the library', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Add document sets' }));
    const dialog = screen.getByRole('dialog', { name: 'Add document sets' });
    expect(within(dialog).queryByLabelText('logs')).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByLabelText('manuals'));
    await userEvent.click(within(dialog).getByLabelText('parts'));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Add' }));

    await waitFor(() => { expect(api.getLibraryDocumentSets).toHaveBeenCalledTimes(2); });
    expect(api.addSetsToLibrary).toHaveBeenCalledTimes(1);
    expect(api.addSetsToLibrary).toHaveBeenCalledWith('lib-1', ['set-3', 'set-4']);
  });

  it('keeps the sets in the table and says why when a removal fails', async () => {
    api.removeSetsFromLibrary.mockRejectedValue(apiError(500, 'Locked'));
    renderPage();
    const row = await screen.findByRole('row', { name: /logs/ });
    await userEvent.click(within(row).getByRole('checkbox'));
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(/document set itself is kept/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: /Remove/ }));

    await waitFor(() => { expect(api.removeSetsFromLibrary).toHaveBeenCalledWith('lib-1', ['set-1']); });
    expect(screen.getByRole('link', { name: 'logs' })).toBeInTheDocument();
  });

  it('closes the panel and returns the focus to the info button', async () => {
    renderPage();
    await screen.findByRole('link', { name: 'logs' });
    await userEvent.click(screen.getByRole('button', { name: 'Close panel' }));
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'About this asset' })).toHaveFocus();
  });

  it('starts with a closed panel on a narrow screen', async () => {
    setWideScreen(false);
    renderPage();
    await screen.findByRole('link', { name: 'logs' });
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
  });

  it('disables every change for a viewer', async () => {
    renderPage({ auth: authStateFixture({ role: 'viewer' }) });
    await screen.findByRole('link', { name: 'logs' });
    for (const name of ['Add purpose', 'Add description', 'Add tags', 'Add document sets']) {
      expect(screen.getByRole('button', { name })).toBeDisabled();
    }
    await userEvent.click(screen.getAllByRole('checkbox')[1]!);
    expect(screen.getByRole('button', { name: 'Remove' })).toBeDisabled();
  });

  it('loads the chat when its panel is opened, and keeps it while another panel is open', async () => {
    renderPage();
    await screen.findByRole('link', { name: 'logs' });
    expect(screen.queryByText('Chat of the library')).not.toBeInTheDocument();

    const chatButton = screen.getByRole('button', { name: 'Chat' });
    await userEvent.click(chatButton);
    const chat = await screen.findByText('Chat of the library');
    expect(screen.queryByRole('complementary', { name: 'About this asset' })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'About this asset' }));
    expect(panel()).toBeVisible();
    expect(chat).toBeInTheDocument();
    expect(chat).not.toBeVisible();

    await userEvent.click(chatButton);
    expect(chat).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Close panel' }));
    expect(chat).not.toBeVisible();
    expect(chatButton).toHaveFocus();
  });

  it('expands the chat over the page and back without loading it again', async () => {
    renderPage();
    const setLink = await screen.findByRole('link', { name: 'logs' });
    await userEvent.click(screen.getByRole('button', { name: 'Chat' }));
    const chat = await screen.findByText('Chat of the library');

    await userEvent.click(screen.getByRole('button', { name: 'Expand to full page' }));
    expect(setLink).not.toBeVisible();
    expect(chat).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'About this asset' }));
    expect(setLink).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Chat' }));
    await userEvent.click(screen.getByRole('button', { name: 'Show beside the page' }));
    expect(setLink).toBeVisible();
    expect(screen.getByText('Chat of the library')).toBe(chat);
  });

  it('tells an unknown library from a failed request', async () => {
    api.getDocumentLibrary.mockRejectedValueOnce(apiError(500, 'Down'));
    renderPage();
    expect(await screen.findByText('Down')).toBeInTheDocument();
    api.getDocumentLibrary.mockRejectedValueOnce(apiError(404, 'No such library'));
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('heading', { name: 'Not found' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Go to the project' })).toBeInTheDocument();
  });
});
