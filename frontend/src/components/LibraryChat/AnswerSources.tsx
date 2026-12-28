import type React from 'react';
import {
  Accordion,
  AccordionItem,
  CodeSnippet,
  InlineNotification,
  Tab,
  TabList,
  TabPanel,
  TabPanels,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
} from '@carbon/react';
import { DataTable, Document, type CarbonIconType } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import type { AgentResult, SqlResult } from '@/types';
import { cellText, columnTitle, noteTexts, queriedTables, splitSources, type SourceDocument } from './agentTexts';
import { messages } from './LibraryChat.messages';
import styles from './AnswerSources.module.scss';

interface ScrollAreaProps {
  readonly label: string;
  readonly children: React.ReactNode;
}

/** A part of limited height with a scrollbar of its own. */
export function ScrollArea({ label, children }: ScrollAreaProps): React.JSX.Element {
  return (
    // Keyboard users can only scroll what they can focus.
    <div className={styles.scrollArea} role="region" aria-label={label} tabIndex={0}>{children}</div>
  );
}

function Rows({ columns, rows }: SqlResult['data']): React.JSX.Element {
  const intl = useIntl();
  if (rows.length === 0) { return <p>{intl.formatMessage(messages.noRows)}</p>; }

  // Document IDs and empty columns say nothing to a reader.
  const namedColumns = columns.map((name, index) => ({ name, index })).filter(({ name }) => name !== 'id');
  if (namedColumns.length === 0) { return <p>{intl.formatMessage(messages.onlyIds)}</p>; }

  const filledColumns = namedColumns.filter(({ index }) => rows.some((row) => (row[index] ?? '') !== ''));
  const shownColumns = filledColumns.length > 0 ? filledColumns : namedColumns;
  return (
    <ScrollArea label={intl.formatMessage(messages.rowsTab)}>
      <Table size="sm" className={styles.table}>
        <TableHead>
          <TableRow>
            {/* eslint-disable react/no-array-index-key -- rows have no ID, and neither rows nor columns change order */}
            {shownColumns.map(({ name, index }) => <TableHeader key={index}>{columnTitle(name)}</TableHeader>)}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((row, rowIndex) => (
            <TableRow key={rowIndex}>
              {shownColumns.map(({ index }) => <TableCell key={index}>{cellText(row[index])}</TableCell>)}
            </TableRow>
          ))}
          {/* eslint-enable react/no-array-index-key */}
        </TableBody>
      </Table>
    </ScrollArea>
  );
}

/** The rows and the statement of a query in two tabs. */
export function QueriedTable({ data, metadata }: SqlResult): React.JSX.Element {
  const intl = useIntl();
  return (
    <Tabs>
      <TabList aria-label={intl.formatMessage(messages.tableViews)}>
        <Tab>{intl.formatMessage(messages.rowsTab)}</Tab>
        <Tab>{intl.formatMessage(messages.sqlTab)}</Tab>
      </TabList>
      <TabPanels>
        <TabPanel className={styles.tabPanel}><Rows columns={data.columns} rows={data.rows} /></TabPanel>
        <TabPanel className={styles.tabPanel}>
          <CodeSnippet
            type="multi"
            wrapText
            className={styles.sql}
            copyButtonDescription={intl.formatMessage(messages.copySql)}
            feedback={intl.formatMessage(messages.copied)}
          >
            {metadata.statement}
          </CodeSnippet>
        </TabPanel>
      </TabPanels>
    </Tabs>
  );
}

interface SourceTitleProps {
  readonly icon: CarbonIconType;
  readonly text: string;
  readonly detail?: string;
}

function SourceTitle({ icon: Icon, text, detail }: SourceTitleProps): React.JSX.Element {
  return (
    <span className={styles.sourceTitle}>
      <Icon />
      <span>{text}</span>
      {detail && <span className={styles.sourceDetail}>{detail}</span>}
    </span>
  );
}

function Passages({ passages }: Pick<SourceDocument, 'passages'>): React.JSX.Element[] {
  return passages.map((text) => <blockquote key={text} className={styles.passage}>{text}</blockquote>);
}

/** Documents with their name and their passages. */
export function Documents({ documents }: { readonly documents: SourceDocument[] }): React.JSX.Element[] {
  const intl = useIntl();
  return documents.map((document) => (
    <section key={document.id}>
      <h4 className={styles.documentName}>{document.name ?? intl.formatMessage(messages.unnamedDocument)}</h4>
      <Passages passages={document.passages} />
    </section>
  ));
}

/** What was left out of an answer, and the passages and tables behind it. All of it is plain text. */
export function AnswerSources({ result }: { readonly result: AgentResult }): React.JSX.Element {
  const intl = useIntl();
  const { cited, others } = splitSources(result);
  const notes = noteTexts(intl, result.additional_info.notes);
  // Nothing was left out of the search then.
  const onlyLostCitation = result.additional_info.notes.join() === 'agent_citation_removed';

  return (
    <div className={styles.details}>
      {result.status !== 'success' && (
        <InlineNotification
          kind="warning"
          lowContrast
          hideCloseButton
          title={intl.formatMessage(onlyLostCitation ? messages.uncheckedTitle : messages.incompleteTitle)}
          subtitle={notes.join(' ')}
        />
      )}
      {result.results.length > 0 && (
        <>
          <h3>{intl.formatMessage(messages.sources)}</h3>
          <Accordion className={styles.sources}>
            {cited.map((document) => (
              <AccordionItem
                key={document.id}
                title={<SourceTitle icon={Document} text={document.name ?? intl.formatMessage(messages.unnamedDocument)} />}
              >
                <Passages passages={document.passages} />
              </AccordionItem>
            ))}
            {queriedTables(result).map(({ table, reason }, index) => (
              <AccordionItem
                // eslint-disable-next-line react/no-array-index-key -- the same statement can run twice
                key={index}
                title={
                  <SourceTitle
                    icon={DataTable}
                    text={reason ?? intl.formatMessage(messages.queriedTable)}
                    detail={intl.formatMessage(messages.tableRows, { count: table.data.rows.length })}
                  />
                }
              >
                {/* eslint-disable-next-line react/jsx-props-no-spreading */}
                <QueriedTable {...table} />
              </AccordionItem>
            ))}
            {others.length > 0 && (
              <AccordionItem title={intl.formatMessage(messages.otherDocuments, { count: others.length })}>
                <Documents documents={others} />
              </AccordionItem>
            )}
          </Accordion>
        </>
      )}
    </div>
  );
}
