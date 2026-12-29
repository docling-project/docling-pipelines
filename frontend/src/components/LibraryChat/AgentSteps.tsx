import type React from 'react';
import { useId, useState } from 'react';
import { Button, Loading } from '@carbon/react';
import { ChevronDown, ChevronUp, DataTable, Edit, Search, SubtractLarge, type CarbonIconType } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import type { AgentStep } from '@/types';
import { hasResult, stepOutcome, stepTitle } from './agentTexts';
import { messages } from './LibraryChat.messages';
import { StepResult } from './StepResult';
import styles from './AgentSteps.module.scss';

const ACTION_ICONS: Partial<Record<string, CarbonIconType>> = {
  search_text: Search,
  query_tables: DataTable,
  write_answer: Edit,
};

export interface AgentStepsProps {
  readonly queryId: string;
  readonly steps: AgentStep[];
  readonly running: boolean;
  /** How long the whole run took. */
  readonly durationMs?: number;
}

/** What the agent does while it works on a question. Folds into one line when it is done. */
export function AgentSteps({ queryId, steps, running, durationMs }: AgentStepsProps): React.JSX.Element {
  const intl = useIntl();
  const listId = useId();
  /** Whether the list is unfolded after the run. */
  const [unfolded, setUnfolded] = useState(false);
  const [openSteps, setOpenSteps] = useState<Partial<Record<number, boolean>>>({});
  const summary = durationMs === undefined
    ? intl.formatMessage(messages.stepCount, { count: steps.length })
    : intl.formatMessage(messages.stepCountAndTime, { count: steps.length, seconds: Math.max(1, Math.round(durationMs / 1000)) });

  const toggleStep = (index: number): void => {
    const next = { ...openSteps, [index]: !openSteps[index] };
    setOpenSteps(next);
    // The end of the run must not fold away what the user reads.
    if (running) { setUnfolded(Object.values(next).includes(true)); }
  };

  return (
    <div>
      {!running && (
        <Button
          kind="ghost"
          size="sm"
          className={styles.toggle}
          renderIcon={unfolded ? ChevronUp : ChevronDown}
          aria-expanded={unfolded}
          aria-controls={listId}
          onClick={() => { setUnfolded(!unfolded); }}
        >
          {summary}
        </Button>
      )}
      <ol id={listId} className={styles.steps} hidden={!running && !unfolded} aria-live="polite">
        {steps.map((step, index) => (
          // eslint-disable-next-line react/no-array-index-key -- steps have no ID and are only ever added at the end
          <Step key={index} step={step} open={openSteps[index]} onToggle={() => { toggleStep(index); }}>
            <StepResult queryId={queryId} stepIndex={index} />
          </Step>
        ))}
        {running && !steps.some(({ status }) => status === 'running') && (
          <li className={`${styles.row} ${styles.current}`}>
            <Spinner />
            <span>{intl.formatMessage(messages.thinking)}</span>
          </li>
        )}
      </ol>
    </div>
  );
}

interface StepProps {
  readonly step: AgentStep;
  /** Undefined until the user opens the step for the first time. */
  readonly open: boolean | undefined;
  readonly onToggle: () => void;
  readonly children: React.ReactNode;
}

/** One row of the list. A step that found something is a button, and `children` is its result. */
function Step({ step, open, onToggle, children }: StepProps): React.JSX.Element {
  const intl = useIntl();
  const resultId = useId();
  const Icon = ACTION_ICONS[step.action] ?? SubtractLarge;
  const title = stepTitle(intl, step);
  const isRunning = step.status === 'running';
  const row = (
    <>
      {isRunning ? <Spinner /> : <Icon aria-label={title} />}
      <span>{step.reason ?? title}</span>
      <span className={styles.outcome}>{stepOutcome(intl, step)}</span>
    </>
  );

  if (!hasResult(step)) { return <li className={`${styles.row} ${isRunning ? styles.current : ''}`}>{row}</li>; }
  return (
    <li>
      <button
        type="button"
        className={`${styles.row} ${styles.opener}`}
        aria-expanded={open ?? false}
        aria-controls={resultId}
        onClick={onToggle}
      >
        {row}
        {open ? <ChevronUp /> : <ChevronDown />}
      </button>
      <div id={resultId} hidden={!open}>{open !== undefined && children}</div>
    </li>
  );
}

/** The text beside it says what is going on. */
function Spinner(): React.JSX.Element {
  return <span className={styles.spinner} aria-hidden="true"><Loading small withOverlay={false} /></span>;
}
