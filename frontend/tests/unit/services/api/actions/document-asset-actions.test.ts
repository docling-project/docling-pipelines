import { describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../mocks/server';
import {
  addSetsToLibrary,
  getProjectDocumentLibraries,
  getProjectDocumentSets,
  updateDocumentSetTags,
} from '@/services/api';

/** Serves `total` items of project p1 the way the list routes do: a page at a time and without a total. */
const pageOf = (request: Request, total: number): Array<{ id: string }> => {
  const { searchParams } = new URL(request.url);
  if (searchParams.get('container_id') !== 'p1') { return []; }
  const offset = Number(searchParams.get('offset'));
  const count = Math.max(0, Math.min(Number(searchParams.get('limit')), total - offset));
  return Array.from({ length: count }, (_, index) => ({ id: String(offset + index) }));
};

describe('document asset actions', () => {
  it.each([0, 99, 100, 250])('reads all %i items over several pages', async (total) => {
    server.use(
      http.get('*/api/document-libraries', ({ request }) => HttpResponse.json(pageOf(request, total))),
      http.get('*/api/document-sets', ({ request }) => HttpResponse.json({ items: pageOf(request, total) }))
    );
    expect(await getProjectDocumentLibraries('p1')).toHaveLength(total);
    expect(new Set((await getProjectDocumentSets('p1')).map(({ id }) => id)).size).toBe(total);
  });

  it('splits a long list of IDs so that each request stays within the limit of the API', async () => {
    const sent: string[] = [];
    server.use(http.put('*/api/document-libraries/lib/document-sets', ({ request }) => {
      sent.push(new URL(request.url).searchParams.get('document_sets_ids') ?? '');
      return new HttpResponse(null, { status: 204 });
    }));
    const ids = Array.from({ length: 30 }, () => crypto.randomUUID());

    await addSetsToLibrary('lib', ids);

    expect(sent).toHaveLength(3);
    expect(sent.every((value) => value.length <= 500)).toBe(true);
    expect(sent.join(',').split(',')).toEqual(ids);
  });

  it('keeps the other metadata when the tags change', async () => {
    let sent: unknown;
    server.use(
      http.get('*/api/document-sets/set', () => HttpResponse.json({ metadata: { owner: 'dana', tags: ['old'] } })),
      http.patch('*/api/document-sets/set', async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({});
      })
    );

    await updateDocumentSetTags('set', ['new']);

    expect(sent).toEqual({ metadata: { owner: 'dana', tags: ['new'] } });
  });
});
