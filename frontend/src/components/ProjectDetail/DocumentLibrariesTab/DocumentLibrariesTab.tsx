import type React from 'react';
import { useCallback, useState } from 'react';
import { Button } from '@carbon/react';
import { Add } from '@carbon/icons-react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import { useIntl } from 'react-intl';
import { useNavigate } from 'react-router-dom';
import { PermissionTooltip, SharedDataTable } from '@/components/common';
import { documentAssetMessages, LoadError, renderAssetCell } from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import { useLoad, usePermissionReason, useTheme } from '@/hooks';
import { getProjectDocumentLibraries } from '@/services/api';
import { go } from '@/utils';
import { CreateLibraryModal } from './CreateLibraryModal';
import { messages } from './DocumentLibrariesTab.messages';

/** Table of the document libraries of a project. */
export function DocumentLibrariesTab({ projectId }: { readonly projectId: string }): React.JSX.Element {
  const intl = useIntl();
  const navigate = useNavigate();
  const { isDarkMode } = useTheme();
  const { createReason } = usePermissionReason();
  const { data: libraries, error, loading, reload } = useLoad(
    useCallback(() => getProjectDocumentLibraries(projectId), [projectId])
  );
  const [creating, setCreating] = useState(false);

  if (error) { return <LoadError error={error} onRetry={() => { void reload(); }} />; }

  return (
    <>
      <SharedDataTable
        loading={loading}
        headers={[
          { key: 'name', header: intl.formatMessage(documentAssetMessages.columnName) },
          { key: 'description', header: intl.formatMessage(documentAssetMessages.description) },
          { key: 'documentSets', header: intl.formatMessage(documentAssetMessages.columnDocumentSets) },
          { key: 'tags', header: intl.formatMessage(documentAssetMessages.tags) },
        ]}
        rows={(libraries ?? []).map((library) => ({
          id: library.library_id,
          name: library.name,
          description: library.description ?? '',
          documentSets: library.document_set_ids.length,
          tags: library.tags ?? [],
        }))}
        renderCell={renderAssetCell((id) => generateRoute.documentLibrary(id, projectId))}
        searchable
        searchKeys={['name', 'description']}
        searchPlaceholder={intl.formatMessage(messages.findLibrary)}
        renderToolbarActions={() => (
          <PermissionTooltip reason={createReason} align="bottom-end">
            <Button disabled={createReason !== null} renderIcon={Add} onClick={() => { setCreating(true); }}>
              {intl.formatMessage(messages.newLibrary)}
            </Button>
          </PermissionTooltip>
        )}
        emptyState={(
          <NoDataEmptyState
            size="sm"
            illustrationTheme={isDarkMode ? 'dark' : 'light'}
            title={intl.formatMessage(messages.emptyTitle)}
            subtitle={intl.formatMessage(messages.emptySubtitle)}
          />
        )}
      />

      {creating && (
        <CreateLibraryModal
          projectId={projectId}
          onCreated={({ library_id }) => { go(navigate, generateRoute.documentLibrary(library_id, projectId)); }}
          onClose={() => { setCreating(false); }}
        />
      )}
    </>
  );
}
