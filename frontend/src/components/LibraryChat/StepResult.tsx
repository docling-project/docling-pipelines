import type React from 'react';
import { useCallback, useRef } from 'react';
import { Button, SkeletonText } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { useLoad } from '@/hooks';
import { getAgentStepResults } from '@/services/api';
import type { AgentResult } from '@/types';
import { getApiError } from '@/utils';
import { groupPassages } from './agentTexts';
import { Documents, QueriedTable, ScrollArea } from './AnswerSources';
import { errorMessages, messages } from './LibraryChat.messages';
import styles from './StepResult.module.scss';

interface StepResultProps {
  readonly queryId: string;
  readonly stepIndex: number;
}

/** What one step of the agent found. Loads when it is mounted. */
export function StepResult({ queryId, stepIndex }: StepResultProps): React.JSX.Element {
  const intl = useIntl();
  const container = useRef<HTMLDivElement>(null);
  const { data: results, error, loading, reload } = useLoad(
    useCallback(() => getAgentStepResults(queryId, stepIndex), [queryId, stepIndex])
  );
  const expired = getApiError(error).status === 404;

  const retry = (): void => {
    // The button is about to disappear.
    container.current?.focus();
    void reload();
  };

  return (
    // The list around it announces new steps and would read out the whole result, too.
    <div ref={container} className={styles.result} aria-live="off" aria-busy={loading} tabIndex={-1}>
      {loading && <SkeletonText paragraph lineCount={3} />}
      {error !== undefined && (
        <>
          <p role="alert">{intl.formatMessage(expired ? errorMessages.expired : messages.stepLoadFailed)}</p>
          {!expired && (
            <Button kind="ghost" size="sm" className={styles.retry} renderIcon={Renew} onClick={retry}>
              {intl.formatMessage(messages.tryAgain)}
            </Button>
          )}
        </>
      )}
      {results && <Results results={results} />}
    </div>
  );
}

function Results({ results }: Pick<AgentResult, 'results'>): React.JSX.Element {
  const intl = useIntl();
  const documents = groupPassages(results);
  const tables = results.filter((result) => result.source === 'sql');
  if (documents.length === 0 && tables.length === 0) { return <p>{intl.formatMessage(messages.emptyStep)}</p>; }

  return (
    <>
      {documents.length > 0 && (
        <ScrollArea label={intl.formatMessage(messages.foundPassages)}><Documents documents={documents} /></ScrollArea>
      )}
      {tables.map((table, index) => (
        // eslint-disable-next-line react/no-array-index-key, react/jsx-props-no-spreading -- a loaded result does not change
        <QueriedTable key={index} {...table} />
      ))}
    </>
  );
}
