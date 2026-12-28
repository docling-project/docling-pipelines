import type { IntlShape, MessageDescriptor } from 'react-intl';
import type { AgentPassage, AgentResult, AgentStep } from '@/types';
import { getApiError } from '@/utils';
import { ResultExpiredError } from './agentRun';
import { errorMessages, messages, noteMessages } from './LibraryChat.messages';

const ACTION_TITLES: Partial<Record<string, MessageDescriptor>> = {
  search_text: messages.searchText,
  query_tables: messages.queryTables,
  write_answer: messages.writeAnswer,
};

/** Why the agent takes a step, if it said so, and what it does, with the state or the number of results. */
export function stepTitle(intl: IntlShape, { action, status, reason, result_count }: AgentStep): string {
  const title = intl.formatMessage(ACTION_TITLES[action] ?? messages.otherAction);
  let outcome = intl.formatMessage(messages.stepDone, { title });
  if (status === 'running') {
    outcome = intl.formatMessage(messages.stepRunning, { title });
  } else if (status === 'failed') {
    outcome = intl.formatMessage(messages.stepFailed, { title });
  } else if (result_count !== null) {
    outcome = intl.formatMessage(messages.stepResults, { title, count: result_count });
  }
  return reason ? intl.formatMessage(messages.stepWithReason, { reason, outcome }) : outcome;
}

const NOTE_TEXTS: Partial<Record<string, MessageDescriptor>> = {
  no_vector_store: noteMessages.vectorStore,
  no_stores_found: noteMessages.vectorStore,
  no_stores_attempted: noteMessages.vectorStore,
  no_embedding_model: noteMessages.embedding,
  embedding_type_unsupported: noteMessages.embedding,
  embedding_model_not_allowed: noteMessages.embedding,
  embedding_conflict: noteMessages.embedding,
  provider_unsupported: noteMessages.connection,
  connection_not_configured: noteMessages.connection,
  acl_protected_store_skipped: noteMessages.acl,
  store_failed: noteMessages.storeFailed,
  document_set_limit: noteMessages.setLimit,
  sql_disabled: noteMessages.sqlOff,
  sql_not_applicable: noteMessages.sqlOff,
  sql_unsupported_backend: noteMessages.sqlOff,
  sql_target_invalid: noteMessages.sqlOff,
  sql_unavailable: noteMessages.sqlOff,
  sql_rejected: noteMessages.sqlFailed,
  sql_timeout: noteMessages.sqlFailed,
  sql_failed: noteMessages.sqlFailed,
  sql_rows_truncated: noteMessages.rowsTruncated,
  agent_stopped_early: noteMessages.stoppedEarly,
  agent_citation_removed: noteMessages.citationRemoved,
};

/** The notes of a result in plain words, each once. */
export const noteTexts = (intl: IntlShape, notes: string[]): string[] =>
  [...new Set(notes.map((note) => intl.formatMessage(NOTE_TEXTS[note] ?? noteMessages.other)))];

/** Why a question failed, in plain words. The message of the API is not shown, as it can repeat a document. */
export function errorText(intl: IntlShape, error: unknown): string {
  const { status, code } = getApiError(error);
  if (error instanceof ResultExpiredError) { return intl.formatMessage(errorMessages.expired); }
  if (code === 'retrieval_agent_disabled') { return intl.formatMessage(errorMessages.agentDisabled); }
  if (code === 'retrieval_disabled') { return intl.formatMessage(errorMessages.retrievalDisabled); }
  if (code === 'retrieval_queue_full') { return intl.formatMessage(errorMessages.tooMany); }
  if (status === 401 || status === 403) { return intl.formatMessage(errorMessages.noAccess); }
  return intl.formatMessage(errorMessages.general);
}

/** A column name as a reader would write it: `entity_investor_name` becomes `Investor name`. */
export function columnTitle(column: string): string {
  const words = column.replace(/^entity_/, '').replace(/_/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : column;
}

/** A table value as text. */
export function cellText(value: unknown): string {
  if (value === null || value === undefined) { return '–'; }
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

export interface SourceDocument {
  id: string;
  name: string | null;
  passages: string[];
}

/** The passages of a result, grouped by document in the order in which the documents first appear. */
function groupPassages(results: AgentResult['results']): SourceDocument[] {
  const documents = new Map<string, SourceDocument>();
  const passages: AgentPassage[] = results.flatMap((result) => (result.source === 'vector' ? result.data : []));
  for (const { document_id, document_name, text } of passages) {
    const id = document_id ?? document_name ?? '';
    const document = documents.get(id) ?? { id, name: document_name, passages: [] };
    if (text && !document.passages.includes(text)) { document.passages.push(text); }
    documents.set(id, document);
  }
  return [...documents.values()];
}

/** A document that the answer knows only from the row of a queried table. The row stands in for a passage. */
function findTableRow(results: AgentResult['results'], id: string): SourceDocument | undefined {
  for (const result of results) {
    if (result.source !== 'sql') { continue; }
    const { columns, rows } = result.data;
    const row = rows.find((cells) => cells.includes(id));
    if (row) {
      const name = row[columns.indexOf('document_name')];
      const cells = columns.flatMap((column, index) => (row[index] === id ? [] : `${column}: ${cellText(row[index])}`));
      return { id, name: typeof name === 'string' ? name : null, passages: [cells.join('\n')] };
    }
  }
  return undefined;
}

/** `[doc:a]`, or several documents as in `[doc:a, doc:b]`. Some models write the brackets as 【】. */
const CITATION = /[[【]doc:([^[\]【】]*)[\]】]/g;

const citedIds = (ids: string): string[] => ids.split(',').map((id) => id.trim().replace(/^doc:\s*/, ''));

/** The documents that the answer cites, in the order of their first citation, and the others that were found. */
export function splitSources({ generated_text, results }: AgentResult): { cited: SourceDocument[]; others: SourceDocument[] } {
  const found = groupPassages(results);
  const ids = new Set([...(generated_text ?? '').matchAll(CITATION)].flatMap(([, inner]) => citedIds(inner ?? '')));
  return {
    cited: [...ids].flatMap((id) => found.find((document) => document.id === id) ?? findTableRow(results, id) ?? []),
    others: found.filter(({ id }) => !ids.has(id)),
  };
}

/** Replaces each citation in an answer by the numbers of its documents in the list of cited documents. */
export function numberCitations(answer: string, cited: SourceDocument[]): string {
  return answer.replace(CITATION, (citation, inner: string) => {
    const numbers = citedIds(inner)
      .map((id) => cited.findIndex((document) => document.id === id) + 1)
      .filter((number) => number > 0);
    return numbers.map((number) => `[${number}]`).join(' ') || citation;
  });
}
