import type React from 'react';
import { useCallback } from 'react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import { useIntl } from 'react-intl';
import { SharedDataTable } from '@/components/common';
import {
  documentAssetMessages,
  documentSetTags,
  documentSize,
  LoadError,
  renderAssetCell,
} from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import { useLoad, useTheme } from '@/hooks';
import { getProjectDocumentSets } from '@/services/api';
import { messages } from './DocumentSetsTab.messages';

/** Table of the document sets that the flows of a project wrote. */
export function DocumentSetsTab({ projectId }: { readonly projectId: string }): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();
  const { data: documentSets, error, loading, reload } = useLoad(
    useCallback(() => getProjectDocumentSets(projectId), [projectId])
  );

  if (error) { return <LoadError error={error} onRetry={() => { void reload(); }} />; }

  return (
    <SharedDataTable
      loading={loading}
      headers={[
        { key: 'name', header: intl.formatMessage(documentAssetMessages.columnName) },
        { key: 'description', header: intl.formatMessage(documentAssetMessages.description) },
        { key: 'documents', header: intl.formatMessage(documentAssetMessages.columnDocuments) },
        { key: 'size', header: intl.formatMessage(documentAssetMessages.size) },
        { key: 'tags', header: intl.formatMessage(documentAssetMessages.tags) },
      ]}
      rows={(documentSets ?? []).map((set) => ({
        id: set.id,
        name: set.name,
        description: set.description ?? '',
        documents: set.total_documents,
        size: documentSize(set.total_size_bytes),
        tags: documentSetTags(set),
      }))}
      renderCell={renderAssetCell((id) => generateRoute.documentSet(id, projectId))}
      searchable
      searchKeys={['name', 'description']}
      searchPlaceholder={intl.formatMessage(messages.findSet)}
      emptyState={(
        <NoDataEmptyState
          size="sm"
          illustrationTheme={isDarkMode ? 'dark' : 'light'}
          title={intl.formatMessage(messages.emptyTitle)}
          subtitle={intl.formatMessage(messages.emptySubtitle)}
        />
      )}
    />
  );
}
