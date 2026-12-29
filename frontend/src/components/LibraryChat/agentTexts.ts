import type { IntlShape, MessageDescriptor } from 'react-intl';
import type { AgentPassage, AgentResult, AgentStep, CitedDocument, SqlResult } from '@/types';
import { getApiError } from '@/utils';
import { ResultExpiredError } from './agentRun';
import { errorMessages, messages, noteMessages } from './LibraryChat.messages';
import { escapeMarkdown } from './safeMarkdown';

const ACTION_TITLES: Partial<Record<string, MessageDescriptor>> = {
  search_text: messages.searchText,
  query_tables: messages.queryTables,
  write_answer: messages.writeAnswer,
};

/** What the agent does in a step. */
export const stepTitle = (intl: IntlShape, { action }: AgentStep): string =>
  intl.formatMessage(ACTION_TITLES[action] ?? messages.otherAction);

/** Whether a step has a result to open. */
export const hasResult = ({ action, status, result_count: count }: AgentStep): boolean =>
  status === 'done' && action !== 'write_answer' && count !== null && count > 0;

/** What a step found, or nothing when there is nothing to count. */
export function stepOutcome(intl: IntlShape, { action, status, result_count: count }: AgentStep): string | null {
  if (status === 'failed') { return intl.formatMessage(messages.stepFailed); }
  if (status === 'running' || count === null) { return null; }
  return intl.formatMessage(action === 'query_tables' ? messages.tableRows : messages.passageCount, { count });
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

/** 15 significant digits are exact in a double. More only show its rounding noise, as in 0.30000000000000004. */
const withoutNoise = (value: unknown): unknown =>
  (typeof value === 'number' && !Number.isInteger(value) ? Number(value.toPrecision(15)) : value);

/** A table value as text. */
export function cellText(value: unknown): string {
  if (value === null || value === undefined) { return '–'; }
  return typeof value === 'object'
    ? JSON.stringify(value, (_key, item: unknown) => withoutNoise(item))
    : String(withoutNoise(value));
}

export interface SourceDocument {
  id: string;
  name: string | null;
  passages: string[];
}

/** The passages of a result, grouped by document in the order in which the documents first appear. */
export function groupPassages(results: AgentResult['results']): SourceDocument[] {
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

/** The first table row of a document, for one that no passage shows. The ID is left out, as a reader does not know it. */
function tableRow(results: AgentResult['results'], id: string): string[] {
  for (const result of results) {
    if (result.source !== 'sql') { continue; }
    const { columns, rows } = result.data;
    const cells = rows.find((row) => row.includes(id));
    if (cells) {
      const lines = columns.flatMap((column, index) =>
        (cells[index] === id ? [] : `${columnTitle(column)}: ${cellText(cells[index])}`));
      return lines.length > 0 ? [lines.join('\n')] : [];
    }
  }
  return [];
}

/** The documents that the answer cites, in the order of their first citation, and the others that were found. */
export function splitSources({ results, additional_info }: AgentResult): { cited: SourceDocument[]; others: SourceDocument[] } {
  const found = groupPassages(results);
  const cited = additional_info.cited_documents.map(({ document_id: id, document_name: name }) => ({
    id,
    name,
    passages: found.find((document) => document.id === id)?.passages ?? tableRow(results, id),
  }));
  const citedIds = new Set(cited.map(({ id }) => id));
  return { cited, others: found.filter(({ id }) => !citedIds.has(id)) };
}

/** `[doc:a]`, or several documents as in `[doc:a, doc:b]`. Some models write the brackets as 【】. */
const CITATION = /[[【]doc:([^[\]【】]*)[\]】]/g;

/** Replaces each citation in an answer by the names of its documents, because a reader does not know their IDs. */
export function nameCitations(answer: string, cited: CitedDocument[], unnamed: string): string {
  const names = new Map(cited.map(({ document_id, document_name }) => [document_id, document_name ?? unnamed]));
  return answer.replace(CITATION, (_, inner: string) => {
    // An ID can hold a comma itself.
    const ids = names.has(inner.trim()) ? [inner.trim()] : inner.split(',').map((id) => id.trim().replace(/^doc:\s*/, ''));
    const shown = new Set(ids.map((id) => names.get(id) ?? unnamed));
    return escapeMarkdown(`[${[...shown].join(', ')}]`);
  });
}

/**
 * The queried tables with the reason why the agent queried each. Steps have no link to a table, but both are in the
 * order in which the agent ran them, and only a statement that ran has a table.
 */
export function queriedTables({ results, additional_info }: AgentResult): Array<{ table: SqlResult; reason: string | null }> {
  const steps = additional_info.agent_trace.filter(({ action, status }) => action === 'query_tables' && status === 'done');
  return results.filter((result) => result.source === 'sql').map((table, index) => ({ table, reason: steps[index]?.reason ?? null }));
}
