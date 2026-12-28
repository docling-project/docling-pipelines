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
import { cellText, noteTexts, splitSources, type SourceDocument } from './agentTexts';
import { messages } from './LibraryChat.messages';
import styles from './AnswerSources.module.scss';

function SqlSource({ data: { columns, rows }, metadata: { statement } }: SqlResult): React.JSX.Element {
  const intl = useIntl();
  return (
    <>
      <div className={styles.tableScroll}>
        <Table size="sm">
          <TableHead>
            <TableRow>
              {/* Rows have no ID, column names can repeat, and neither changes order. */}
              {/* eslint-disable react/no-array-index-key */}
              {columns.map((column, index) => <TableHeader key={index}>{column}</TableHeader>)}
            </TableRow>
          </TableHead>
          <TableBody>
            {rows.map((row, rowIndex) => (
              <TableRow key={rowIndex}>
                {row.map((value, index) => <TableCell key={index}>{cellText(value)}</TableCell>)}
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

function Passages({ passages }: Pick<SourceDocument, 'passages'>): React.JSX.Element[] {
  return passages.map((text) => <blockquote key={text} className={styles.passage}>{text}</blockquote>);
}

/** What was left out of an answer, and the passages and tables behind it. All of it is plain text. */
export function AnswerSources({ result }: { readonly result: AgentResult }): React.JSX.Element {
  const intl = useIntl();
  const { cited, others } = splitSources(result);
  const tables = result.results.filter((item) => item.source === 'sql');
  const notes = noteTexts(intl, result.additional_info.notes);
  const documentName = ({ name }: SourceDocument): string => name ?? intl.formatMessage(messages.unnamedDocument);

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
      {result.results.length > 0 && (
        <>
          <h3>{intl.formatMessage(messages.sources)}</h3>
          <Accordion>
            {cited.map((document, index) => (
              <AccordionItem key={document.id} title={`${index + 1}. ${documentName(document)}`}>
                <Passages passages={document.passages} />
              </AccordionItem>
            ))}
            {tables.map((table, index) => (
              <AccordionItem
                // eslint-disable-next-line react/no-array-index-key -- the same statement can run twice
                key={index}
                title={intl.formatMessage(messages.tableRows, { count: table.data.rows.length })}
              >
                {/* eslint-disable-next-line react/jsx-props-no-spreading */}
                <SqlSource {...table} />
              </AccordionItem>
            ))}
            {others.length > 0 && (
              <AccordionItem title={intl.formatMessage(messages.otherDocuments, { count: others.length })}>
                {others.map((document) => (
                  <section key={document.id}>
                    <h4>{documentName(document)}</h4>
                    <Passages passages={document.passages} />
                  </section>
                ))}
              </AccordionItem>
            )}
          </Accordion>
        </>
      )}
    </div>
  );
}
