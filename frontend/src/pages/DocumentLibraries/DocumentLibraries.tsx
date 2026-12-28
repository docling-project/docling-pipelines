import type React from 'react';
import { useState } from 'react';
import { Button, Tab, TabList, TabPanel, TabPanels, Tabs } from '@carbon/react';
import { Add } from '@carbon/icons-react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import { useIntl } from 'react-intl';
import { useNavigate } from 'react-router-dom';
import { PageLayout } from '@/components';
import { PermissionButtonElement, SharedDataTable } from '@/components/common';
import {
  documentAssetMessages,
  documentSetTags,
  documentSize,
  LoadError,
  renderAssetCell,
} from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import { useLoad, usePermissionReason, useTheme } from '@/hooks';
import { getAllDocumentLibraries, getAllDocumentSets } from '@/services/api';
import { go } from '@/utils';
import { CreateLibraryModal } from './CreateLibraryModal';
import { messages } from './DocumentLibraries.messages';
import styles from './DocumentLibraries.module.scss';

/** Lists of all document libraries and all document sets. */
export function DocumentLibraries(): React.JSX.Element {
  const intl = useIntl();
  const navigate = useNavigate();
  const { isDarkMode } = useTheme();
  const { createReason } = usePermissionReason();
  const libraries = useLoad(getAllDocumentLibraries);
  const documentSets = useLoad(getAllDocumentSets);
  const [creating, setCreating] = useState(false);

  const createButtonProps = {
    disabled: createReason !== null,
    renderIcon: Add,
    ...(createReason && { as: PermissionButtonElement, permissionReason: createReason }),
  };

  const nameHeader = { key: 'name', header: intl.formatMessage(documentAssetMessages.columnName) };
  const descriptionHeader = { key: 'description', header: intl.formatMessage(documentAssetMessages.description) };
  const tagsHeader = { key: 'tags', header: intl.formatMessage(documentAssetMessages.tags) };

  return (
    <PageLayout fullBleed>
      <div className={styles.page}>
        <h1 className={styles.title}>{intl.formatMessage(messages.title)}</h1>
        <Tabs>
          <TabList aria-label={intl.formatMessage(messages.tabsLabel)} className={styles.tabs}>
            <Tab>{intl.formatMessage(messages.title)}</Tab>
            <Tab>{intl.formatMessage(messages.documentSetsTab)}</Tab>
          </TabList>
          <TabPanels>
            <TabPanel className={styles.panel}>
              {libraries.error ? (
                <LoadError error={libraries.error} onRetry={() => { void libraries.reload(); }} />
              ) : (
                <SharedDataTable
                  loading={libraries.loading}
                  headers={[
                    nameHeader,
                    descriptionHeader,
                    { key: 'documentSets', header: intl.formatMessage(documentAssetMessages.columnDocumentSets) },
                    tagsHeader,
                  ]}
                  rows={(libraries.data ?? []).map((library) => ({
                    id: library.library_id,
                    name: library.name,
                    description: library.description ?? '',
                    documentSets: library.document_set_ids.length,
                    tags: library.tags ?? [],
                  }))}
                  renderCell={renderAssetCell(generateRoute.documentLibrary)}
                  searchable
                  searchKeys={['name', 'description']}
                  searchPlaceholder={intl.formatMessage(messages.findLibrary)}
                  renderToolbarActions={() => (
                    // eslint-disable-next-line react/jsx-props-no-spreading -- shared with the empty state
                    <Button {...createButtonProps} onClick={() => { setCreating(true); }}>
                      {intl.formatMessage(messages.newLibrary)}
                    </Button>
                  )}
                  emptyState={(
                    <NoDataEmptyState
                      size="sm"
                      illustrationTheme={isDarkMode ? 'dark' : 'light'}
                      title={intl.formatMessage(messages.noLibrariesTitle)}
                      subtitle={intl.formatMessage(messages.noLibrariesSubtitle)}
                    />
                  )}
                />
              )}
            </TabPanel>
            <TabPanel className={styles.panel}>
              {documentSets.error ? (
                <LoadError error={documentSets.error} onRetry={() => { void documentSets.reload(); }} />
              ) : (
                <SharedDataTable
                  loading={documentSets.loading}
                  headers={[
                    nameHeader,
                    descriptionHeader,
                    { key: 'documents', header: intl.formatMessage(documentAssetMessages.columnDocuments) },
                    { key: 'size', header: intl.formatMessage(documentAssetMessages.size) },
                    tagsHeader,
                  ]}
                  rows={(documentSets.data ?? []).map((set) => ({
                    id: set.id,
                    name: set.name,
                    description: set.description ?? '',
                    documents: set.total_documents,
                    size: documentSize(set.total_size_bytes),
                    tags: documentSetTags(set),
                  }))}
                  renderCell={renderAssetCell(generateRoute.documentSet)}
                  searchable
                  searchKeys={['name', 'description']}
                  searchPlaceholder={intl.formatMessage(messages.findSet)}
                  emptyState={(
                    <NoDataEmptyState
                      size="sm"
                      illustrationTheme={isDarkMode ? 'dark' : 'light'}
                      title={intl.formatMessage(messages.noSetsTitle)}
                      subtitle={intl.formatMessage(messages.noSetsSubtitle)}
                    />
                  )}
                />
              )}
            </TabPanel>
          </TabPanels>
        </Tabs>
      </div>

      {creating && (
        <CreateLibraryModal
          onCreated={(library) => { go(navigate, generateRoute.documentLibrary(library.library_id)); }}
          onClose={() => { setCreating(false); }}
        />
      )}
    </PageLayout>
  );
}
