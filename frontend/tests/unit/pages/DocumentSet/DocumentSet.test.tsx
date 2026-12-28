import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { DocumentSet } from '@/pages/DocumentSet';
import type { DataCardFlow, DataCardOperator } from '@/types';
import { dataCardFixture, documentSetFixture, libraryFixture } from '../../../mocks/fixtures/documentAssets.fixture';
import { renderWithProviders } from '../../../utils/renderWithProviders';

const api = vi.hoisted(() => ({
  addSetsToLibrary: vi.fn(),
  getDataCard: vi.fn(),
  getDocumentSet: vi.fn(),
  getFlow: vi.fn(),
  getJobRun: vi.fn(),
  getProject: vi.fn(),
  getProjectDocumentLibraries: vi.fn(),
  patchDataCard: vi.fn(),
  patchDocumentSet: vi.fn(),
  removeSetsFromLibrary: vi.fn(),
  updateDocumentSetTags: vi.fn(),
}));
vi.mock('@/services/api', async (importOriginal) => ({ ...(await importOriginal<object>()), ...api }));

const operator = (type: string, overrides: Partial<DataCardOperator> = {}): DataCardOperator =>
  ({ type, node_id: null, name: null, sources: [], derivative_store: null, ...overrides });
const flow = (id: string, bucket: string): DataCardFlow => ({
  details: {
    id,
    name: `${id}_name`,
    jobs: [{
      id: `${id}-job`,
      name: `${id}_job`,
      runs: [{
        id: `${id}-run`,
        executed_at: '2026-12-12T15:20:00Z',
        operators: [
          operator('ingest_source', { sources: [{ input: 's3', name: bucket, paths: [] }] }),
          operator('extract_operator'),
          operator('entity_store', {
            derivative_store: { name: 'duckdb', connection: null, path: null, entities: [{ name: 'entity_part', path: 'entity_part' }] },
          }),
          operator('vectordb', { derivative_store: { name: 'milvus', connection: null, path: `${id}_index` } }),
        ],
      }],
    }],
  },
});

const renderPage = (): void => {
  renderWithProviders(
    <Routes><Route path="/projects/:project_id/document-sets/:document_set_id" element={<DocumentSet />} /></Routes>,
    { initialEntries: ['/projects/p1/document-sets/set-1'] }
  );
};

describe('DocumentSet', () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    vi.mocked(window.matchMedia).mockImplementation((query) => ({
      matches: true, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
    }) as unknown as MediaQueryList);
    api.getDocumentSet.mockResolvedValue(documentSetFixture());
    api.getDataCard.mockResolvedValue(dataCardFixture());
    api.getProject.mockRejectedValue(new Error('down'));
    api.getProjectDocumentLibraries.mockResolvedValue([
      libraryFixture({ document_set_ids: ['set-1', 'x'] }),
      libraryFixture({ library_id: 'lib-2', name: 'training', document_set_ids: ['set-1'] }),
      libraryFixture({ library_id: 'lib-3', name: 'archive' }),
    ]);
  });

  it('shows both flows, links only what still exists and lists each store', async () => {
    api.getDataCard.mockResolvedValue(dataCardFixture({ flows: [flow('live', 'bucket_a'), flow('gone', 'bucket_b')] }));
    api.getFlow.mockImplementation((id: string) =>
      id === 'live' ? Promise.resolve({ data: { container_id: 'p1' } }) : Promise.reject(new Error('404')));
    api.getJobRun.mockResolvedValue({ data: {} });
    renderPage();

    expect(await screen.findByRole('link', { name: 'live_name' })).toHaveAttribute('href', '/flows/live?project_id=p1');
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href')))
      .toContain('/flows/live/runs/live-run?project_id=p1');
    expect(screen.getByText('gone_name')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'gone_name' })).not.toBeInTheDocument();
    expect(screen.getByText('bucket_a')).toBeInTheDocument();
    expect(screen.getByText('bucket_b')).toBeInTheDocument();

    const [operators] = screen.getAllByRole('table');
    expect(within(operators!).getAllByRole('cell').map((cell) => cell.textContent))
      .toEqual(['Ingest data', 'Extract Content', 'Entity store', 'Store in Vector Database']);
    expect(screen.getByRole('row', { name: 'live_index Vector index milvus – live_index' })).toBeInTheDocument();
    expect(screen.getByRole('row', { name: 'gone_index Vector index milvus – gone_index' })).toBeInTheDocument();
    expect(screen.getAllByRole('row', { name: 'entity_part Entity table duckdb – entity_part' })).toHaveLength(1);
  });

  it('says that nothing was recorded', async () => {
    renderPage();
    expect(await screen.findByText(/Nothing was recorded yet/)).toBeInTheDocument();
  });

  it('changes one value of the data card and sends nothing else', async () => {
    api.getDataCard.mockResolvedValue(dataCardFixture({ purpose: 'Repairs' }));
    api.patchDataCard.mockResolvedValue(dataCardFixture({ purpose: 'Repairs', summary: 'Two years of logs' }));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Add summary' }));
    await userEvent.type(screen.getByLabelText('Summary'), 'Two years of logs');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('Two years of logs')).toBeInTheDocument();
    expect(screen.getByText('Repairs')).toBeInTheDocument();
    expect(api.patchDataCard).toHaveBeenCalledWith('set-1', { summary: 'Two years of logs' });
  });

  it.each([['Kim', { id: 'Kim', type: 'team' }], ['', null]])('saves the curator "%s"', async (text, curator) => {
    api.getDataCard.mockResolvedValue(dataCardFixture({ curator: { id: 'Lee', type: 'team' } }));
    api.patchDataCard.mockResolvedValue(dataCardFixture({ curator }));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Edit curator' }));
    await userEvent.clear(screen.getByLabelText('Curator'));
    if (text) { await userEvent.type(screen.getByLabelText('Curator'), text); }
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => { expect(api.patchDataCard).toHaveBeenCalledWith('set-1', { curator }); });
  });

  it('saves tags and shows them', async () => {
    api.updateDocumentSetTags.mockResolvedValue(documentSetFixture({ metadata: { tags: ['turbine'] } }));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Add tags' }));
    await userEvent.type(within(screen.getByRole('dialog')).getByRole('textbox'), 'turbine{Enter}');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('turbine')).toBeInTheDocument();
    expect(api.updateDocumentSetTags).toHaveBeenCalledWith('set-1', ['turbine']);
  });

  it('lists the containing libraries and adds the set to another one', async () => {
    renderPage();
    expect(await screen.findByRole('link', { name: 'wind_farm' })).toHaveAttribute('href', '/projects/p1/document-libraries/lib-1');
    expect(api.getProjectDocumentLibraries).toHaveBeenCalledWith('p1');
    expect(screen.getByRole('link', { name: 'training' })).toBeInTheDocument();
    expect(screen.queryByText('archive')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Add document libraries' }));
    const dialog = screen.getByRole('dialog', { name: 'Add document libraries' });
    await userEvent.click(within(dialog).getByLabelText('archive'));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Add' }));
    await waitFor(() => { expect(api.addSetsToLibrary).toHaveBeenCalledWith('lib-3', ['set-1']); });
  });

  it('removes the set from every selected library', async () => {
    renderPage();
    const row = await screen.findByRole('row', { name: /wind_farm/ });
    await userEvent.click(within(row).getByRole('checkbox'));
    await userEvent.click(within(screen.getByRole('row', { name: /training/ })).getByRole('checkbox'));
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(/2 libraries/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: /Remove/ }));
    await waitFor(() => {
      expect(api.removeSetsFromLibrary.mock.calls).toEqual([['lib-1', ['set-1']], ['lib-2', ['set-1']]]);
    });
  });
});
