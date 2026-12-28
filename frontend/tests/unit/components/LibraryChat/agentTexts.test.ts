import { createIntl } from 'react-intl';
import { describe, expect, it } from 'vitest';
import { ResultExpiredError } from '@/components/LibraryChat/agentRun';
import {
  columnTitle,
  errorText,
  noteTexts,
  numberCitations,
  splitSources,
  stepTitle,
} from '@/components/LibraryChat/agentTexts';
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
    [{ status: 'done', reason: 'Find the total', result_count: 1 }, 'Find the total – Query the tables (1 result)'],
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

  it('numbers the documents in the order in which the answer cites them, and keeps the others apart', () => {
    const answer = 'See [doc:b], [doc:a] and [doc:b], not [doc:gone].';
    const { cited, others } = splitSources({
      generated_text: answer,
      results: [{
        source: 'vector',
        data: [passage('a', 'a.pdf', 'one'), passage('unused', 'c.pdf', 'x'), passage('b', null, 'two'), passage('a', 'a.pdf', 'three')],
      }],
    } as never);
    expect(cited.map(({ name, passages }) => [name, passages])).toEqual([[null, ['two']], ['a.pdf', ['one', 'three']]]);
    expect(others.map(({ name }) => name)).toEqual(['c.pdf']);
    expect(numberCitations(answer, cited)).toBe('See [1], [2] and [1], not [doc:gone].');
  });

  it('numbers combined citations and documents that only a table row names', () => {
    const answer = 'Two [doc:a, doc:row] and 【doc:named】.';
    const { cited } = splitSources({
      generated_text: answer,
      results: [
        { source: 'sql', data: { columns: ['id', 'total', 'note'], rows: [['row', 12.5, null]] } },
        { source: 'sql', data: { columns: ['id', 'document_name'], rows: [['named', 'n.pdf']] } },
        { source: 'vector', data: [passage('a', 'a.pdf', 'one')] },
      ],
    } as never);
    expect(cited).toEqual([
      { id: 'a', name: 'a.pdf', passages: ['one'] },
      { id: 'row', name: null, passages: ['total: 12.5\nnote: –'] },
      { id: 'named', name: 'n.pdf', passages: ['document_name: n.pdf'] },
    ]);
    expect(numberCitations(answer, cited)).toBe('Two [1] [2] and [3].');
  });

  it.each([
    ['entity_investor_name', 'Investor name'],
    ['total', 'Total'],
    ['entity_', 'entity_'],
  ])('writes the column %s for a reader', (column, title) => {
    expect(columnTitle(column)).toBe(title);
  });
});
