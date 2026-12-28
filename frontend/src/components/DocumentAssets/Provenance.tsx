import type React from 'react';
import { useCallback } from 'react';
import { useIntl } from 'react-intl';
import { PreloadLink, SharedDataTable } from '@/components/common';
import { PROVIDER_BRAND_LABELS } from '@/components/PropertiesPanel/CustomPanels/IngestSource/constants';
import { generateRoute } from '@/config';
import { getOperatorLabel } from '@/constants/operatorLabels';
import { useLoad } from '@/hooks';
import { getFlow, getJobRun } from '@/services/api';
import type { DataCardFlow } from '@/types';
import { formatDateTime } from '@/utils';
import { MISSING_VALUE } from './assetHelpers';
import { messages } from './Provenance.messages';
import { collectOutputs, collectSources, findLatestRun, hasValidTime } from './latestRuns';
import styles from './Provenance.module.scss';

interface FactProps {
  readonly label: string;
  readonly children: React.ReactNode;
}

function Fact({ label, children }: FactProps): React.JSX.Element {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function MaybeLink({ to, text }: { readonly to: string | undefined; readonly text: string }): React.JSX.Element {
  return to ? <PreloadLink to={to} className="cds--link">{text}</PreloadLink> : <>{text}</>;
}

/** Links to the flow and its run, as far as they still exist. A failed lookup only costs the link. */
async function findLinks(flowId: string | null, runId: string | undefined | null): Promise<{ flow?: string; run?: string }> {
  if (!flowId) { return {}; }
  const [flow, run] = await Promise.allSettled([getFlow(flowId), runId ? getJobRun(runId) : Promise.reject(new Error())]);
  if (flow.status === 'rejected') { return {}; }
  const projectId = flow.value.data.container_id ?? '';
  return {
    flow: generateRoute.flowDetail(flowId, projectId),
    run: runId && run.status === 'fulfilled' ? generateRoute.runDetails(flowId, runId, projectId) : undefined,
  };
}

function FlowProvenance({ flow }: { readonly flow: DataCardFlow }): React.JSX.Element {
  const intl = useIntl();
  const { id: flowId, name: flowName } = flow.details;
  const { job, run } = findLatestRun(flow);
  const operators = run?.operators ?? [];
  const sources = collectSources(operators);
  const runId = run?.id;
  const { data: links } = useLoad(useCallback(() => findLinks(flowId, runId), [flowId, runId]));

  const runText = run && (hasValidTime(run) && run.executed_at
    ? formatDateTime(run.executed_at)
    : intl.formatMessage(messages.timeMissing));

  return (
    <>
      <div className={styles.card}>
        <h3>{intl.formatMessage(messages.source)}</h3>
        {sources.length === 0 && <p>{intl.formatMessage(messages.noSource)}</p>}
        {sources.map(({ input, name, paths }) => (
          <dl key={JSON.stringify([input, name, paths])} className={styles.facts}>
            <Fact label={intl.formatMessage(messages.connection)}>
              {input ? PROVIDER_BRAND_LABELS[input] ?? input : MISSING_VALUE}
            </Fact>
            <Fact label={intl.formatMessage(messages.location)}>{name ?? MISSING_VALUE}</Fact>
            <Fact label={intl.formatMessage(messages.paths)}>{paths.join(', ') || MISSING_VALUE}</Fact>
          </dl>
        ))}
      </div>

      <div className={styles.card}>
        <h3>{intl.formatMessage(messages.flow)}</h3>
        <dl className={styles.facts}>
          <Fact label={intl.formatMessage(messages.flowName)}>
            <MaybeLink to={links?.flow} text={flowName ?? flowId ?? MISSING_VALUE} />
          </Fact>
          <Fact label={intl.formatMessage(messages.jobName)}>{job?.name ?? job?.id ?? MISSING_VALUE}</Fact>
          <Fact label={intl.formatMessage(messages.lastRun)}>
            <MaybeLink to={links?.run} text={runText ?? MISSING_VALUE} />
          </Fact>
        </dl>
        <h3>{intl.formatMessage(messages.operators)}</h3>
        <div className={styles.table}>
          <SharedDataTable
            headers={[{ key: 'name', header: intl.formatMessage(messages.operatorName) }]}
            rows={operators.map(({ type, name }, index) => ({
              id: String(index),
              name: type ? getOperatorLabel(type).label : name ?? MISSING_VALUE,
            }))}
            pageSizes={[5, 10, 20]}
            initialPageSize={5}
            paginated={operators.length > 5}
            emptyState={<p>{intl.formatMessage(messages.noOperators)}</p>}
          />
        </div>
      </div>
    </>
  );
}

/** What wrote to a document set: sources, flow, job and operators per flow, then the output of all flows. */
export function Provenance({ flows }: { readonly flows: DataCardFlow[] }): React.JSX.Element {
  const intl = useIntl();

  if (flows.length === 0) {
    return <div className={styles.card}><p>{intl.formatMessage(messages.empty)}</p></div>;
  }

  return (
    <>
      {flows.map((flow) => <FlowProvenance key={flow.details.id ?? flow.details.name} flow={flow} />)}
      <div className={styles.card}>
        <h3>{intl.formatMessage(messages.output)}</h3>
        <div className={styles.table}>
          <SharedDataTable
            headers={[
              { key: 'name', header: intl.formatMessage(messages.outputName) },
              { key: 'type', header: intl.formatMessage(messages.outputType) },
              { key: 'store', header: intl.formatMessage(messages.store) },
              { key: 'connection', header: intl.formatMessage(messages.connection) },
              { key: 'path', header: intl.formatMessage(messages.path) },
            ]}
            rows={collectOutputs(flows).map(({ type, name, store, connection, path }) => ({
              id: JSON.stringify([type, name, store, connection, path]),
              name: name ?? MISSING_VALUE,
              type: intl.formatMessage(messages[type]),
              store: store ?? MISSING_VALUE,
              connection: connection ?? MISSING_VALUE,
              path: path ?? MISSING_VALUE,
            }))}
            paginated={false}
            emptyState={<p>{intl.formatMessage(messages.noOutput)}</p>}
          />
        </div>
      </div>
    </>
  );
}
