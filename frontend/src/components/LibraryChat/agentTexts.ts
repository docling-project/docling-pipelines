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

/** What the agent does in a step, with its state or its number of results. */
export function stepTitle(intl: IntlShape, { action, status, result_count }: AgentStep): string {
  const title = intl.formatMessage(ACTION_TITLES[action] ?? messages.otherAction);
  if (status === 'running') { return intl.formatMessage(messages.stepRunning, { title }); }
  if (status === 'failed') { return intl.formatMessage(messages.stepFailed, { title }); }
  return result_count === null
    ? intl.formatMessage(messages.stepDone, { title })
    : intl.formatMessage(messages.stepResults, { title, count: result_count });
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

/** Replaces `[doc:<id>]` in an answer by the number of that document in the list of sources. */
export function numberCitations(answer: string, documents: SourceDocument[]): string {
  return answer.replace(/\[doc:([^\]]+)\]/g, (citation, id: string) => {
    const index = documents.findIndex((document) => document.id === id.trim());
    return index === -1 ? citation : `[${index + 1}]`;
  });
}
