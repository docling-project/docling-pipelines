import { createIntl } from 'react-intl';
import { describe, expect, it } from 'vitest';
import { ResultExpiredError } from '@/components/LibraryChat/agentRun';
import {
  errorText,
  groupPassages,
  noteTexts,
  numberCitations,
  stepTitle,
} from '@/components/LibraryChat/agentTexts';
import { escapeMarkdown } from '@/components/LibraryChat/safeMarkdown';
import type { AgentStep } from '@/types';

const intl = createIntl({ locale: 'en', onError: () => undefined });
const failure = (status: number, code = ''): unknown => ({ response: { status, data: { errors: [{ code }] } } });
const passage = (document_id: string | null, document_name: string | null, text: string): unknown =>
  ({ document_id, document_name, text });

describe('agent texts', () => {
  it.each<[Partial<AgentStep>, string]>([
    [{ status: 'running' }, 'Query the tables (running)'],
    [{ status: 'done', result_count: 0 }, 'Query the tables (no results)'],
    [{ status: 'done', result_count: 1 }, 'Query the tables (1 result)'],
    [{ status: 'done', result_count: null }, 'Query the tables (done)'],
    [{ status: 'failed' }, 'Query the tables (no usable result)'],
  ])('describes the step %j', (state, title) => {
    const step = { action: 'query_tables', reason: null, result_count: null, document_count: null, ...state } as AgentStep;
    expect(stepTitle(intl, step)).toBe(title);
  });

  it.each([
    [failure(501, 'retrieval_agent_disabled'), 'administrator'],
    [failure(503, 'retrieval_disabled'), 'administrator'],
    [failure(503, 'retrieval_queue_full'), 'Too many questions'],
    [failure(403), 'do not have access'],
    [new ResultExpiredError(), 'no longer available'],
    [new Error('Network Error'), 'because of an error'],
  ])('explains the failure %#', (error, text) => {
    expect(errorText(intl, error)).toContain(text);
  });

  it('says each note once, also one it does not know', () => {
    expect(noteTexts(intl, ['sql_failed', 'sql_timeout', 'from_the_future'])).toEqual([
      'Some table queries did not work.', 'Something was left out.',
    ]);
  });

  it('groups passages by document and numbers the citations', () => {
    const documents = groupPassages([
      { source: 'vector', data: [passage('a', 'a.pdf', 'one'), passage('b', null, 'two'), passage('a', 'a.pdf', 'three')] },
    ] as never);
    expect(documents.map(({ name, passages }) => [name, passages])).toEqual([['a.pdf', ['one', 'three']], [null, ['two']]]);
    expect(numberCitations('See [doc:b] and [doc:a], not [doc:c].', documents)).toBe('See [2] and [1], not [doc:c].');
  });

  it('escapes every character that Markdown reads', () => {
    expect(escapeMarkdown('    <b> *x* 1. www.a.b')).toBe('\\<b\\> \\*x\\* 1\\. www\\.a\\.b');
  });
});
