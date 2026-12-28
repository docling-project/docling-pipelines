import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  scope: {
    id: 'src.components.LibraryChat.scope',
    defaultMessage: 'Each question is answered on its own.',
  },
  newSession: {
    id: 'src.components.LibraryChat.newSession',
    defaultMessage: 'New session',
  },
  noDocumentSets: {
    id: 'src.components.LibraryChat.noDocumentSets',
    defaultMessage: 'This library has no document sets yet',
  },
  noDocumentSetsHint: {
    id: 'src.components.LibraryChat.noDocumentSetsHint',
    defaultMessage: 'Add a document set on the Overview tab to ask questions about it.',
  },
  assistantName: {
    id: 'src.components.LibraryChat.assistantName',
    defaultMessage: 'Library',
  },
  placeholder: {
    id: 'src.components.LibraryChat.placeholder',
    defaultMessage: 'Ask a question',
  },
  steps: {
    id: 'src.components.LibraryChat.steps',
    defaultMessage: 'Steps',
  },
  stopButton: {
    id: 'src.components.LibraryChat.stopButton',
    defaultMessage: 'Stop',
  },
  stopped: {
    id: 'src.components.LibraryChat.stopped',
    defaultMessage: 'You stopped this question.',
  },
  thinking: {
    id: 'src.components.LibraryChat.thinking',
    defaultMessage: 'Thinking',
  },
  searchText: {
    id: 'src.components.LibraryChat.searchText',
    defaultMessage: 'Search the documents',
  },
  queryTables: {
    id: 'src.components.LibraryChat.queryTables',
    defaultMessage: 'Query the tables',
  },
  writeAnswer: {
    id: 'src.components.LibraryChat.writeAnswer',
    defaultMessage: 'Write the answer',
  },
  otherAction: {
    id: 'src.components.LibraryChat.otherAction',
    defaultMessage: 'Work on the question',
  },
  stepWithReason: {
    id: 'src.components.LibraryChat.stepWithReason',
    defaultMessage: '{reason} – {outcome}',
  },
  stepRunning: {
    id: 'src.components.LibraryChat.stepRunning',
    defaultMessage: '{title} (running)',
  },
  stepDone: {
    id: 'src.components.LibraryChat.stepDone',
    defaultMessage: '{title} (done)',
  },
  stepResults: {
    id: 'src.components.LibraryChat.stepResults',
    defaultMessage: '{title} ({count, plural, =0 {no results} one {# result} other {# results}})',
  },
  stepFailed: {
    id: 'src.components.LibraryChat.stepFailed',
    defaultMessage: '{title} (no usable result)',
  },
  noQuestion: {
    id: 'src.components.LibraryChat.noQuestion',
    defaultMessage: 'What would you like to know about the documents in this library?',
  },
  noAnswer: {
    id: 'src.components.LibraryChat.noAnswer',
    defaultMessage: 'No answer was found.',
  },
  noAnswerWithSources: {
    id: 'src.components.LibraryChat.noAnswerWithSources',
    defaultMessage: 'No answer was written. These are the sources that were found.',
  },
  incompleteTitle: {
    id: 'src.components.LibraryChat.incompleteTitle',
    defaultMessage: 'This result is incomplete',
  },
  sources: {
    id: 'src.components.LibraryChat.sources',
    defaultMessage: 'Sources',
  },
  unnamedDocument: {
    id: 'src.components.LibraryChat.unnamedDocument',
    defaultMessage: 'Document without a name',
  },
  otherDocuments: {
    id: 'src.components.LibraryChat.otherDocuments',
    defaultMessage: 'Found but not cited ({count, plural, one {# document} other {# documents}})',
  },
  tableRows: {
    id: 'src.components.LibraryChat.tableRows',
    defaultMessage: 'Queried table ({count, plural, =0 {no rows} one {# row} other {# rows}})',
  },
  sqlStatement: {
    id: 'src.components.LibraryChat.sqlStatement',
    defaultMessage: 'SQL statement',
  },
});

export const errorMessages = defineMessages({
  agentDisabled: {
    id: 'src.components.LibraryChat.error.agentDisabled',
    defaultMessage: 'The agent is turned off. An administrator has to turn it on before you can ask questions.',
  },
  retrievalDisabled: {
    id: 'src.components.LibraryChat.error.retrievalDisabled',
    defaultMessage: 'Retrieval is turned off. An administrator has to turn it on before you can ask questions.',
  },
  tooMany: {
    id: 'src.components.LibraryChat.error.tooMany',
    defaultMessage: 'Too many questions are running right now. Ask again in a moment.',
  },
  noAccess: {
    id: 'src.components.LibraryChat.error.noAccess',
    defaultMessage: 'You do not have access to ask questions about this library.',
  },
  expired: {
    id: 'src.components.LibraryChat.error.expired',
    defaultMessage: 'The result is no longer available. Ask the question again.',
  },
  general: {
    id: 'src.components.LibraryChat.error.general',
    defaultMessage: 'The question could not be answered because of an error. Ask it again.',
  },
});

/** Why a result is incomplete. The keys are the note codes of the API. */
export const noteMessages = defineMessages({
  vectorStore: {
    id: 'src.components.LibraryChat.note.vectorStore',
    defaultMessage: 'Some document sets have no text that can be searched.',
  },
  embedding: {
    id: 'src.components.LibraryChat.note.embedding',
    defaultMessage: 'Some document sets could not be searched because of their embedding model.',
  },
  connection: {
    id: 'src.components.LibraryChat.note.connection',
    defaultMessage: 'Some stores are not set up for searching.',
  },
  acl: {
    id: 'src.components.LibraryChat.note.acl',
    defaultMessage: 'Some document sets were left out because they are protected by access control.',
  },
  storeFailed: {
    id: 'src.components.LibraryChat.note.storeFailed',
    defaultMessage: 'Some stores could not be reached.',
  },
  setLimit: {
    id: 'src.components.LibraryChat.note.setLimit',
    defaultMessage: 'The library has more document sets than one question can cover.',
  },
  sqlOff: {
    id: 'src.components.LibraryChat.note.sqlOff',
    defaultMessage: 'Tables were not queried.',
  },
  sqlFailed: {
    id: 'src.components.LibraryChat.note.sqlFailed',
    defaultMessage: 'Some table queries did not work.',
  },
  rowsTruncated: {
    id: 'src.components.LibraryChat.note.rowsTruncated',
    defaultMessage: 'Not all rows of a table are shown.',
  },
  stoppedEarly: {
    id: 'src.components.LibraryChat.note.stoppedEarly',
    defaultMessage: 'The agent stopped before it had looked at everything.',
  },
  citationRemoved: {
    id: 'src.components.LibraryChat.note.citationRemoved',
    defaultMessage: 'A reference to an unknown document was removed from the answer.',
  },
  other: {
    id: 'src.components.LibraryChat.note.other',
    defaultMessage: 'Something was left out.',
  },
});
