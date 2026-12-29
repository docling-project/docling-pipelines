import { createIntl } from 'react-intl';
import { describe, expect, it } from 'vitest';
import { ResultExpiredError } from '@/components/LibraryChat/agentRun';
import {
  cellText,
  columnTitle,
  errorText,
  noteTexts,
  nameCitations,
  splitSources,
  stepOutcome,
} from '@/components/LibraryChat/agentTexts';
import type { AgentStep } from '@/types';

const intl = createIntl({ locale: 'en', onError: () => undefined });
const failure = (status: number, code = ''): unknown => ({ response: { status, data: { errors: [{ code }] } } });
const passage = (document_id: string | null, document_name: string | null, text: string): unknown =>
  ({ document_id, document_name, text });

describe('agent texts', () => {
  it.each<[Partial<AgentStep>, string | null]>([
    [{ status: 'running' }, null],
    [{ result_count: null }, null],
    [{ result_count: 0 }, 'no rows'],
    [{ result_count: 1 }, '1 row'],
    [{ action: 'search_text', result_count: 10 }, '10 passages'],
    [{ status: 'failed' }, 'no result'],
  ])('says what the step %j found', (state, outcome) => {
    expect(stepOutcome(intl, { action: 'query_tables', status: 'done', ...state } as AgentStep)).toBe(outcome);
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

  it('lists the cited documents first, with a passage or a table row, and keeps the others apart', () => {
    const { cited, others } = splitSources({
      results: [
        { source: 'sql', data: { columns: ['id', 'total', 'note'], rows: [['row', 12.5, null]] } },
        { source: 'vector', data: [passage('unused', 'c.pdf', 'x'), passage('a', 'a.pdf', 'one'), passage('a', 'a.pdf', 'two')] },
      ],
      additional_info: {
        cited_documents: [
          { document_id: 'row', document_name: 'r.pdf' },
          { document_id: 'a', document_name: 'a.pdf' },
          { document_id: 'gone', document_name: null },
        ],
      },
    } as never);
    expect(cited).toEqual([
      { id: 'row', name: 'r.pdf', passages: ['Total: 12.5\nNote: –'] },
      { id: 'a', name: 'a.pdf', passages: ['one', 'two'] },
      { id: 'gone', name: null, passages: [] },
    ]);
    expect(others.map(({ name }) => name)).toEqual(['c.pdf']);
  });

  it('replaces the ID in a citation by the name of the document', () => {
    const cited = [
      { document_id: 'a', document_name: 'a' },
      { document_id: 'b', document_name: 'b' },
      { document_id: 'c, 2026', document_name: 'c' },
      { document_id: 'd', document_name: null },
    ];
    expect(nameCitations('Two [doc:a, doc:b], 【doc:c, 2026】 and [doc:d].', cited, 'no name'))
      .toBe('Two \\[a\\, b\\], \\[c\\] and \\[no name\\].');
  });

  it.each([
    [84578.74000000002, '84578.74'],
    [0.1 + 0.2, '0.3'],
    [-84578.74000000002, '-84578.74'],
    [-12, '-12'],
    [1234.5678, '1234.5678'],
    [Number.MAX_SAFE_INTEGER, '9007199254740991'],
    ['84578.74000000002', '84578.74000000002'],
    [[0.1 + 0.2, '007'], '[0.3,"007"]'],
    [null, '–'],
  ])('writes the table value %j without rounding noise', (value, text) => {
    expect(cellText(value)).toBe(text);
  });

  it.each([
    ['entity_investor_name', 'Investor name'],
    ['total', 'Total'],
    ['entity_', 'entity_'],
  ])('writes the column %s for a reader', (column, title) => {
    expect(columnTitle(column)).toBe(title);
  });
});
