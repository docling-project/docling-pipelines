import type React from 'react';
import { useId, useState } from 'react';
import { Button, Loading } from '@carbon/react';
import { ChevronDown, ChevronUp, DataTable, Edit, Search, SubtractLarge, type CarbonIconType } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import type { AgentStep } from '@/types';
import { stepOutcome, stepTitle } from './agentTexts';
import { messages } from './LibraryChat.messages';
import styles from './AgentSteps.module.scss';

const ACTION_ICONS: Partial<Record<string, CarbonIconType>> = {
  search_text: Search,
  query_tables: DataTable,
  write_answer: Edit,
};

export interface AgentStepsProps {
  readonly steps: AgentStep[];
  readonly running: boolean;
  /** How long the whole run took. */
  readonly durationMs?: number;
}

/** What the agent does while it works on a question. Folds into one line when it is done. */
export function AgentSteps({ steps, running, durationMs }: AgentStepsProps): React.JSX.Element {
  const intl = useIntl();
  const listId = useId();
  const [open, setOpen] = useState(false);
  const summary = durationMs === undefined
    ? intl.formatMessage(messages.stepCount, { count: steps.length })
    : intl.formatMessage(messages.stepCountAndTime, { count: steps.length, seconds: Math.max(1, Math.round(durationMs / 1000)) });

  return (
    <div>
      {!running && (
        <Button
          kind="ghost"
          size="sm"
          className={styles.toggle}
          renderIcon={open ? ChevronUp : ChevronDown}
          aria-expanded={open}
          aria-controls={listId}
          onClick={() => { setOpen(!open); }}
        >
          {summary}
        </Button>
      )}
      <ol id={listId} className={styles.steps} hidden={!running && !open} aria-live="polite">
        {steps.map((step, index) => (
          // eslint-disable-next-line react/no-array-index-key -- steps have no ID and are only ever added at the end
          <Step key={index} step={step} />
        ))}
        {running && !steps.some(({ status }) => status === 'running') && (
          <li className={styles.current}>
            <Spinner />
            <span>{intl.formatMessage(messages.thinking)}</span>
          </li>
        )}
      </ol>
    </div>
  );
}

function Step({ step }: { readonly step: AgentStep }): React.JSX.Element {
  const intl = useIntl();
  const Icon = ACTION_ICONS[step.action] ?? SubtractLarge;
  const title = stepTitle(intl, step);
  const isRunning = step.status === 'running';
  return (
    <li className={isRunning ? styles.current : undefined}>
      {isRunning ? <Spinner /> : <Icon aria-label={title} />}
      <span>{step.reason ?? title}</span>
      <span className={styles.outcome}>{stepOutcome(intl, step)}</span>
    </li>
  );
}

/** The text beside it says what is going on. */
function Spinner(): React.JSX.Element {
  return <span className={styles.spinner} aria-hidden="true"><Loading small withOverlay={false} /></span>;
}
