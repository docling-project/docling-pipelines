import { describe, expect, it } from 'vitest';
import { collectSources, collectStores, findLatestRun, hasValidTime } from '@/components/DocumentAssets/latestRuns';
import type { DataCardFlow, DataCardOperator, DataCardRun, DataCardStore } from '@/types';

const operator = (overrides: Partial<DataCardOperator> = {}): DataCardOperator =>
  ({ type: 'noop', node_id: null, name: null, sources: [], derivative_store: null, ...overrides });
const run = (id: string, executed_at: string | null, operators: DataCardOperator[] = []): DataCardRun =>
  ({ id, executed_at, operators });
const flow = (...jobs: DataCardRun[][]): DataCardFlow => ({
  details: { id: 'flow', name: 'flow', jobs: jobs.map((runs, index) => ({ id: `job-${index}`, name: null, runs })) },
});
const store = (path: string | null): DataCardStore => ({ name: 'milvus', connection: null, path });

describe('findLatestRun', () => {
  it('finds the latest run over all jobs and compares times, not texts', () => {
    const latest = findLatestRun(flow(
      [run('a', '2026-12-01T10:00:00Z'), run('b', '2026-12-02T01:00:00+05:00')],
      [run('c', '2026-12-01T22:00:00Z')]
    ));
    expect(latest.run?.id).toBe('c');
    expect(latest.job?.id).toBe('job-1');
  });

  it.each([null, 'soon'])('never prefers a run with the time %s', (time) => {
    expect(findLatestRun(flow([run('bad', time), run('good', '2020-01-01T00:00:00Z'), run('bad-2', time)])).run?.id)
      .toBe('good');
    expect(hasValidTime(run('bad', time))).toBe(false);
  });

  it('falls back to the first job when nothing ran, and copes with a flow without jobs', () => {
    expect(findLatestRun(flow([]))).toMatchObject({ job: { id: 'job-0' }, run: undefined });
    expect(findLatestRun(flow())).toEqual({ job: undefined, run: undefined });
  });
});

describe('collectStores and collectSources', () => {
  it('lists each store of the latest runs once', () => {
    const now = '2026-12-02T00:00:00Z';
    const write = (path: string | null): DataCardOperator => operator({ derivative_store: store(path) });
    const flows = [
      flow([run('old', '2026-12-01T00:00:00Z', [write('gone')]), run('new', now, [operator(), write('a'), write('b')])]),
      flow([run('other', now, [write('a'), write(null)])]),
    ];
    expect(collectStores(flows)).toEqual([store('a'), store('b'), store(null)]);
  });

  it('lists each source once', () => {
    const source = { input: 's3', name: 'bucket', paths: ['a/'] };
    const other = { ...source, paths: ['b/'] };
    expect(collectSources([operator({ sources: [source, other] }), operator({ sources: [{ ...source }] })]))
      .toEqual([source, other]);
  });
});
