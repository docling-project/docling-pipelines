import type React from 'react';
import {
  Accordion,
  AccordionItem,
  InlineNotification,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@carbon/react';
import { useIntl } from 'react-intl';
import type { AgentResult, SqlResult } from '@/types';
import { groupPassages, noteTexts } from './agentTexts';
import { messages } from './LibraryChat.messages';
import styles from './AnswerSources.module.scss';

const cellText = (value: unknown): string => {
  if (value === null || value === undefined) { return '–'; }
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
};

function SqlSource({ data: { columns, rows }, metadata: { statement } }: SqlResult): React.JSX.Element {
  const intl = useIntl();
  return (
    <>
      <div className={styles.tableScroll}>
        <Table size="sm">
          <TableHead>
            <TableRow>
              {columns.map((column) => <TableHeader key={column}>{column}</TableHeader>)}
            </TableRow>
          </TableHead>
          <TableBody>
            {/* Rows have no ID and never change order, so the position is a safe key. */}
            {/* eslint-disable react/no-array-index-key */}
            {rows.map((row, rowIndex) => (
              <TableRow key={rowIndex}>
                {row.map((value, index) => <TableCell key={columns[index] ?? index}>{cellText(value)}</TableCell>)}
              </TableRow>
            ))}
            {/* eslint-enable react/no-array-index-key */}
          </TableBody>
        </Table>
      </div>
      <h4>{intl.formatMessage(messages.sqlStatement)}</h4>
      <pre className={styles.sql}><code>{statement}</code></pre>
    </>
  );
}

/** What was left out of an answer, and the passages and tables behind it. All of it is plain text. */
export function AnswerSources({ result }: { readonly result: AgentResult }): React.JSX.Element {
  const intl = useIntl();
  const documents = groupPassages(result.results);
  const tables = result.results.filter((item) => item.source === 'sql');
  const notes = noteTexts(intl, result.additional_info.notes);

  return (
    <div className={styles.details}>
      {result.status !== 'success' && (
        <InlineNotification
          kind="warning"
          lowContrast
          hideCloseButton
          title={intl.formatMessage(messages.incompleteTitle)}
          subtitle={notes.join(' ')}
        />
      )}
      {documents.length + tables.length > 0 && (
        <>
          <h3>{intl.formatMessage(messages.sources)}</h3>
          <Accordion>
            {documents.map(({ id, name, passages }, index) => (
              <AccordionItem
                key={id}
                title={`${index + 1}. ${name ?? intl.formatMessage(messages.unnamedDocument)}`}
              >
                {passages.map((text) => <blockquote key={text} className={styles.passage}>{text}</blockquote>)}
              </AccordionItem>
            ))}
            {tables.map((table) => (
              <AccordionItem
                key={table.metadata.statement}
                title={intl.formatMessage(messages.tableRows, { count: table.data.rows.length })}
              >
                {/* eslint-disable-next-line react/jsx-props-no-spreading */}
                <SqlSource {...table} />
              </AccordionItem>
            ))}
          </Accordion>
        </>
      )}
    </div>
  );
}
