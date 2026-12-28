import type { DataCardFlow, DataCardJob, DataCardOperator, DataCardRun, DataCardSource } from '@/types';

interface LatestRun {
  job: DataCardJob | undefined;
  run: DataCardRun | undefined;
}

/** Milliseconds, or -1 so that a run without a valid time sorts behind every other run. */
const startTime = ({ executed_at }: DataCardRun): number => {
  const time = Date.parse(executed_at ?? '');
  return Number.isNaN(time) ? -1 : time;
};

/** The latest run over all jobs of a flow, with its job. Without any run, the first job alone. */
export function findLatestRun({ details: { jobs } }: DataCardFlow): LatestRun {
  let latest: LatestRun = { job: jobs[0], run: undefined };
  for (const job of jobs) {
    for (const run of job.runs) {
      if (!latest.run || startTime(run) > startTime(latest.run)) { latest = { job, run }; }
    }
  }
  return latest;
}

/** Whether `executed_at` of the run can be shown as a date. */
export const hasValidTime = (run: DataCardRun): boolean => startTime(run) >= 0;

const uniqueBy = <T>(items: T[], key: (item: T) => unknown): T[] =>
  [...new Map(items.map((item) => [JSON.stringify(key(item)), item])).values()];

export const collectSources = (operators: DataCardOperator[]): DataCardSource[] =>
  uniqueBy(operators.flatMap(({ sources }) => sources), ({ input, name, paths }) => [input, name, paths]);

interface FlowOutput {
  type: 'vectorIndex' | 'entityTable';
  name: string | null;
  store: string | null;
  connection: string | null;
  path: string | null;
}

/** Vector indexes and entity tables that the latest run of each flow wrote. */
export function collectOutputs(flows: DataCardFlow[]): FlowOutput[] {
  const outputs = flows
    .flatMap((flow) => findLatestRun(flow).run?.operators ?? [])
    .flatMap(({ derivative_store }): FlowOutput[] => {
      if (!derivative_store) { return []; }
      const { name: store, connection, path, entities } = derivative_store;
      if (!entities) { return [{ type: 'vectorIndex', name: path, store, connection, path }]; }
      return entities.map((table) => ({ type: 'entityTable', name: table.name, store, connection, path: table.path }));
    });
  return uniqueBy(outputs, ({ type, name, store, connection, path }) => [type, name, store, connection, path]);
}
