import { describe, it, expect } from 'vitest';
import { screen } from '@testing-library/react';
import { renderWithProviders } from '../../../../utils/renderWithProviders';
import { Breadcrumb } from '@/components/common/Breadcrumb';
import type { Project } from '@/types';

describe('Breadcrumb', () => {
  it('renders null on top-level /projects route with no actions', () => {
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/projects'],
    });
    expect(container.firstChild).toBeNull();
  });

  it('renders null on /home route', () => {
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/home'],
    });
    expect(container.firstChild).toBeNull();
  });

  it('renders without crashing on /projects/:id route', () => {
    // /projects/abc-123 has only one crumb (the project itself), which is the
    // current page and gets sliced off — component returns null. Just ensure no crash.
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/projects/abc-123'],
    });
    expect(container).toBeTruthy();
  });

  it('renders null on unknown route when no parent crumbs resolve', () => {
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/unknown-route-xyz'],
    });
    expect(container.firstChild).toBeNull();
  });

  it.each(['document-libraries', 'document-sets'])('leads from a page below %s back to that tab of the project', (tab) => {
    renderWithProviders(<Breadcrumb />, {
      initialEntries: [`/projects/p1/${tab}/a1`],
      preloadedState: {
        documentAssets: { names: { a1: 'wind_farm' } },
        projects: { items: { p1: { id: 'p1', name: 'Energy' } as Project }, loading: false, error: null, selectedProjectId: null },
      },
    });
    expect(screen.getAllByRole('link').map((link) => [link.textContent, link.getAttribute('href')]))
      .toEqual([['Projects', '/projects'], ['Energy', `/projects/p1?tab=${tab}`]]);
    expect(screen.getByText('wind_farm').closest('li')).toHaveClass('cds--breadcrumb-item--current');
  });
});
