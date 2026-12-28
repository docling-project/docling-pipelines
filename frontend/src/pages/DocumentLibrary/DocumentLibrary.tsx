import type React from 'react';
import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Loading, Tab, TabList, TabPanel, TabPanels, Tabs } from '@carbon/react';
import { useIntl } from 'react-intl';
import { useParams } from 'react-router-dom';
import {
  aclMessage,
  AssetPage,
  AssetPanel,
  CollapsibleSection,
  documentAssetMessages,
  DocumentSetsChart,
  EditTagsModal,
  EditTextModal,
  LIBRARY_LIMITS,
  LinkedAssetsTable,
  LoadError,
  MISSING_VALUE,
  renderAssetCell,
  SectionTitle,
  ValueCard,
  ValueCardGrid,
} from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import { useAppDispatch, useLoad, usePermissionReason } from '@/hooks';
import {
  addSetsToLibrary,
  getAllDocumentSets,
  getDocumentLibrary,
  getLibraryDocumentSets,
  patchDocumentLibrary,
  removeSetsFromLibrary,
} from '@/services/api';
import { setAssetName } from '@/slices/documentAssetsSlice';
import type { DocumentLibraryPatchRequest } from '@/types';
import { formatBytes, formatNumber } from '@/utils';
import { messages } from './DocumentLibrary.messages';
import styles from './DocumentLibrary.module.scss';

const LibraryChat = lazy(() => import('@/components/LibraryChat').then((m) => ({ default: m.LibraryChat })));

const CHAT_TAB = 1;

/** Page of the library in the address. */
export function DocumentLibrary(): React.JSX.Element {
  const { library_id: libraryId = '' } = useParams();
  // The key gives every library its own state, so nothing of the previous one stays on screen.
  return <LibraryPage key={libraryId} libraryId={libraryId} />;
}

function LibraryPage({ libraryId }: { readonly libraryId: string }): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();
  const { getModifyReason } = usePermissionReason();
  const { data: library, error, reload, setData: setLibrary } = useLoad(
    useCallback(() => getDocumentLibrary(libraryId), [libraryId])
  );
  // The list of all sets fills the add dialog. It is also the only place with the size of a set.
  const sets = useLoad(useCallback(async () => {
    const [members, all] = await Promise.all([getLibraryDocumentSets(libraryId), getAllDocumentSets()]);
    return { members, all };
  }, [libraryId]));
  const [editing, setEditing] = useState<'purpose' | 'description' | 'tags' | null>(null);
  const [tab, setTab] = useState(0);
  const [chatOpened, setChatOpened] = useState(false);

  const name = library?.name;
  useEffect(() => {
    if (name !== undefined) { dispatch(setAssetName({ id: libraryId, name })); }
  }, [dispatch, libraryId, name]);

  const closeDialog = (): void => { setEditing(null); };
  const update = async (body: DocumentLibraryPatchRequest): Promise<void> => {
    setLibrary(await patchDocumentLibrary(libraryId, body));
    closeDialog();
  };

  // A request for many sets is split, so some of it can be stored even when it fails.
  const changeSets = async (change: Promise<void>): Promise<void> => {
    try {
      await change;
    } finally {
      await sets.reload();
    }
  };

  const members = sets.data?.members ?? [];
  const memberIds = new Set(members.map(({ id }) => id));
  const totalSize = sets.data?.all
    .filter(({ id }) => memberIds.has(id))
    .reduce((sum, set) => sum + set.total_size_bytes, 0);
  const setName = (id: string): string => members.find((set) => set.id === id)?.name ?? id;

  const editReason = library ? getModifyReason(library.created_by) : null;
  const tags = library?.tags ?? [];
  const sizeText = (bytes: number | null | undefined): string | null => (bytes === null || bytes === undefined ? null : formatBytes(bytes));
  const purposeLabel = intl.formatMessage(documentAssetMessages.purpose);

  return (
    <AssetPage
      name={name}
      error={error}
      onRetry={() => { void reload(); }}
      renderPanel={(onClose) => (
        <AssetPanel
          assetType={intl.formatMessage(messages.assetType)}
          description={library?.description}
          details={[
            { label: intl.formatMessage(documentAssetMessages.size), value: sizeText(totalSize) ?? MISSING_VALUE },
            {
              label: intl.formatMessage(messages.documentSets),
              value: sets.data ? formatNumber(members.length) : MISSING_VALUE,
            },
          ]}
          tags={tags}
          history={[{ label: intl.formatMessage(messages.createdBy), value: library?.created_by ?? MISSING_VALUE }]}
          editDisabledReason={editReason}
          onEditDescription={() => { setEditing('description'); }}
          onEditTags={() => { setEditing('tags'); }}
          onClose={onClose}
        />
      )}
    >
      <Tabs
        selectedIndex={tab}
        onChange={({ selectedIndex }) => {
          setTab(selectedIndex);
          if (selectedIndex === CHAT_TAB) { setChatOpened(true); }
        }}
      >
        <TabList aria-label={intl.formatMessage(messages.tabsLabel)} className={styles.tabs}>
          <Tab>{intl.formatMessage(messages.overview)}</Tab>
          <Tab>{intl.formatMessage(messages.chat)}</Tab>
        </TabList>
        <TabPanels>
          <TabPanel className={styles.overview}>
            <CollapsibleSection title={intl.formatMessage(documentAssetMessages.details)}>
              <ValueCardGrid>
                <ValueCard
                  title={purposeLabel}
                  value={library?.purpose}
                  onEdit={() => { setEditing('purpose'); }}
                  editDisabledReason={editReason}
                />
                <ValueCard title={intl.formatMessage(messages.finalSize)} value={sizeText(library?.final_size)} />
                <ValueCard title={intl.formatMessage(messages.originalSize)} value={sizeText(library?.original_size)} />
              </ValueCardGrid>
            </CollapsibleSection>

            <CollapsibleSection title={intl.formatMessage(messages.documentSets)}>
              {sets.error !== undefined && <LoadError error={sets.error} onRetry={() => { void sets.reload(); }} />}
              {sets.loading && <Loading withOverlay={false} small />}
              {sets.data && (
                <>
                  <DocumentSetsChart
                    title={intl.formatMessage(messages.topSets)}
                    documentSets={sets.data.members}
                  />
                  <SectionTitle>{intl.formatMessage(messages.allSets)}</SectionTitle>
                  <LinkedAssetsTable
                    headers={[
                      { key: 'name', header: intl.formatMessage(documentAssetMessages.columnName) },
                      { key: 'description', header: intl.formatMessage(documentAssetMessages.description) },
                      { key: 'documents', header: intl.formatMessage(documentAssetMessages.columnDocuments) },
                      { key: 'tags', header: intl.formatMessage(documentAssetMessages.tags) },
                      { key: 'acl', header: intl.formatMessage(documentAssetMessages.aclLabel) },
                    ]}
                    rows={members.map((set) => ({
                      id: set.id,
                      name: set.name ?? set.id,
                      description: set.description ?? '',
                      documents: set.documents?.count ?? MISSING_VALUE,
                      tags: set.tags ?? [],
                      acl: intl.formatMessage(aclMessage(set.propagate_source_acls)),
                    }))}
                    renderCell={renderAssetCell(generateRoute.documentSet)}
                    searchPlaceholder={intl.formatMessage(messages.findSet)}
                    emptyText={intl.formatMessage(messages.noSets)}
                    addLabel={intl.formatMessage(messages.addSets)}
                    addOptions={sets.data.all.filter(({ id }) => !memberIds.has(id))}
                    addDisabledReason={editReason}
                    getRemoveReason={() => editReason}
                    removeTitle={intl.formatMessage(messages.removeTitle)}
                    describeRemoval={(ids) =>
                      intl.formatMessage(messages.removeBody, { count: ids.length, name: setName(ids[0] ?? '') })}
                    onAdd={(ids) => changeSets(addSetsToLibrary(libraryId, ids))}
                    onRemove={(ids) => changeSets(removeSetsFromLibrary(libraryId, ids))}
                  />
                </>
              )}
            </CollapsibleSection>
          </TabPanel>
          <TabPanel className={styles.chat}>
            {chatOpened && sets.error !== undefined && !sets.data && (
              <LoadError error={sets.error} onRetry={() => { void sets.reload(); }} />
            )}
            {chatOpened && sets.data && (
              <Suspense fallback={<Loading withOverlay={false} />}>
                <LibraryChat libraryId={libraryId} hasDocumentSets={members.length > 0} />
              </Suspense>
            )}
          </TabPanel>
        </TabPanels>
      </Tabs>

      {(editing === 'purpose' || editing === 'description') && (
        <EditTextModal
          field={editing === 'purpose' ? purposeLabel : intl.formatMessage(documentAssetMessages.description)}
          value={library?.[editing]}
          maxLength={LIBRARY_LIMITS[editing]}
          onSave={(text) => update({ [editing]: text })}
          onClose={closeDialog}
        />
      )}
      {editing === 'tags' && (
        <EditTagsModal tags={tags} onSave={(newTags) => update({ tags: newTags })} onClose={closeDialog} />
      )}
    </AssetPage>
  );
}
