import type React from 'react';
import { useCallback, useEffect, useState } from 'react';
import { Loading } from '@carbon/react';
import { useIntl } from 'react-intl';
import { useParams } from 'react-router-dom';
import {
  aclMessage,
  AssetPage,
  AssetPanel,
  CollapsibleSection,
  documentAssetMessages,
  documentSetTags,
  documentSize,
  EditTagsModal,
  EditTextModal,
  EntryList,
  LinkedAssetsTable,
  LoadError,
  MISSING_VALUE,
  Provenance,
  renderAssetCell,
  ValueCard,
  ValueCardGrid,
} from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import { useAppDispatch, useLoad, usePermissionReason } from '@/hooks';
import {
  addSetsToLibrary,
  getDataCard,
  getDocumentSet,
  getProjectDocumentLibraries,
  patchDataCard,
  patchDocumentSet,
  removeSetsFromLibrary,
  updateDocumentSetTags,
} from '@/services/api';
import { setAssetName } from '@/slices/documentAssetsSlice';
import type { DataCard, DataCardPatchRequest } from '@/types';
import { formatDateTime, formatNumber } from '@/utils';
import { messages } from './DocumentSet.messages';
import styles from './DocumentSet.module.scss';

const DESCRIPTION_MAX_LENGTH = 10000;

/** Texts of the data card in display order, with the limits of the API. */
const CARD_FIELDS = [
  { key: 'curator', label: messages.curator, maxLength: 256, multiline: false },
  { key: 'purpose', label: documentAssetMessages.purpose, maxLength: 10000, multiline: true },
  { key: 'summary', label: messages.summary, maxLength: 10000, multiline: true },
  { key: 'language', label: messages.language, maxLength: 64, multiline: false },
  { key: 'collection_criteria', label: messages.collectionCriteria, maxLength: 10000, multiline: true },
] as const;

type CardField = (typeof CARD_FIELDS)[number]['key'];

const cardText = (card: DataCard, field: CardField): string | null =>
  field === 'curator' ? card.curator?.id ?? null : card[field];

const cardUpdate = (card: DataCard, field: CardField, text: string): DataCardPatchRequest => {
  if (field === 'curator') {
    return { curator: text ? { id: text, type: card.curator?.type ?? 'user' } : null };
  }
  return { [field]: text || null };
};

/** Page of the document set in the address. */
export function DocumentSet(): React.JSX.Element {
  const { project_id: projectId = '', document_set_id: documentSetId = '' } = useParams();
  // The key gives every set its own state, so nothing of the previous one stays on screen.
  return <DocumentSetPage key={documentSetId} projectId={projectId} documentSetId={documentSetId} />;
}

interface DocumentSetPageProps {
  readonly projectId: string;
  readonly documentSetId: string;
}

function DocumentSetPage({ projectId, documentSetId }: DocumentSetPageProps): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();
  const { createReason, getModifyReason } = usePermissionReason();
  const { data: documentSet, error, reload, setData: setDocumentSet } = useLoad(
    useCallback(() => getDocumentSet(documentSetId), [documentSetId])
  );
  const card = useLoad(useCallback(() => getDataCard(documentSetId), [documentSetId]));
  const libraries = useLoad(useCallback(() => getProjectDocumentLibraries(projectId), [projectId]));
  const [editing, setEditing] = useState<CardField | 'description' | 'tags' | null>(null);

  const name = documentSet?.name;
  useEffect(() => {
    if (name !== undefined) { dispatch(setAssetName({ id: documentSetId, name })); }
  }, [dispatch, documentSetId, name]);

  const closeDialog = (): void => { setEditing(null); };

  const changeLibraries = async (
    libraryIds: string[],
    change: (libraryId: string, documentSetIds: string[]) => Promise<void>
  ): Promise<void> => {
    try {
      for (const libraryId of libraryIds) { await change(libraryId, [documentSetId]); }
    } finally {
      await libraries.reload();
    }
  };

  const projectLibraries = libraries.data ?? [];
  const isMember = (ids: string[]): boolean => ids.includes(documentSetId);
  const containing = projectLibraries.filter((library) => isMember(library.document_set_ids));
  const addable = projectLibraries.filter((library) =>
    !isMember(library.document_set_ids) && getModifyReason(library.created_by) === null);

  const getRemoveReason = (ids: string[]): string | null =>
    containing
      .filter(({ library_id }) => ids.includes(library_id))
      .map(({ created_by }) => getModifyReason(created_by))
      .find((reason) => reason !== null) ?? null;

  const libraryName = (id: string): string =>
    containing.find(({ library_id }) => library_id === id)?.name ?? id;

  // The API does not say who created a set, so every editor may change it.
  const editReason = getModifyReason();
  const editedCardField = CARD_FIELDS.find(({ key }) => key === editing);
  const tags = documentSet ? documentSetTags(documentSet) : [];

  const cardStatus = (
    <>
      {card.error !== undefined && <LoadError error={card.error} onRetry={() => { void card.reload(); }} />}
      {card.loading && <Loading withOverlay={false} small />}
    </>
  );

  return (
    <AssetPage
      projectTab="document-sets"
      name={name}
      error={error}
      onRetry={() => { void reload(); }}
      renderPanel={(onClose) => documentSet && (
        <AssetPanel
          assetType={intl.formatMessage(messages.assetType)}
          description={documentSet.description}
          details={[
            {
              label: intl.formatMessage(documentAssetMessages.size),
              value: documentSize(documentSet.total_size_bytes),
            },
            {
              label: intl.formatMessage(documentAssetMessages.columnDocuments),
              value: formatNumber(documentSet.total_documents),
            },
            { label: intl.formatMessage(messages.pages), value: formatNumber(documentSet.total_pages) },
          ]}
          sections={[
            {
              title: intl.formatMessage(messages.storage),
              content: (
                <EntryList
                  entries={[
                    { label: intl.formatMessage(messages.storageType), value: documentSet.storage_backend },
                    {
                      label: intl.formatMessage(messages.storagePath),
                      value: documentSet.database_path ?? MISSING_VALUE,
                    },
                    {
                      label: intl.formatMessage(messages.storageTable),
                      value: documentSet.table_name ?? MISSING_VALUE,
                    },
                  ]}
                />
              ),
            },
            {
              title: intl.formatMessage(documentAssetMessages.aclLabel),
              content: <p>{intl.formatMessage(aclMessage(card.data?.propagate_source_acls))}</p>,
            },
          ]}
          tags={tags}
          history={[
            { label: intl.formatMessage(messages.created), value: formatDateTime(documentSet.created_at) },
            { label: intl.formatMessage(messages.changed), value: formatDateTime(documentSet.updated_at) },
          ]}
          editDisabledReason={editReason}
          onEditDescription={() => { setEditing('description'); }}
          onEditTags={() => { setEditing('tags'); }}
          onClose={onClose}
        />
      )}
    >
      <div className={styles.sections}>
        <CollapsibleSection title={intl.formatMessage(messages.provenance)}>
          {cardStatus}
          {card.data && <Provenance flows={card.data.flows} />}
        </CollapsibleSection>

        <CollapsibleSection title={intl.formatMessage(messages.libraries)}>
          {libraries.error !== undefined && (
            <LoadError error={libraries.error} onRetry={() => { void libraries.reload(); }} />
          )}
          {libraries.loading && <Loading withOverlay={false} small />}
          {libraries.data && (
            <LinkedAssetsTable
              headers={[
                { key: 'name', header: intl.formatMessage(documentAssetMessages.columnName) },
                { key: 'description', header: intl.formatMessage(documentAssetMessages.description) },
                { key: 'documentSets', header: intl.formatMessage(documentAssetMessages.columnDocumentSets) },
                { key: 'tags', header: intl.formatMessage(documentAssetMessages.tags) },
              ]}
              rows={containing.map((library) => ({
                id: library.library_id,
                name: library.name,
                description: library.description ?? '',
                documentSets: library.document_set_ids.length,
                tags: library.tags ?? [],
              }))}
              renderCell={renderAssetCell((id) => generateRoute.documentLibrary(id, projectId))}
              searchPlaceholder={intl.formatMessage(messages.findLibrary)}
              emptyText={intl.formatMessage(messages.noLibraries)}
              addLabel={intl.formatMessage(messages.addLibraries)}
              addOptions={addable.map(({ library_id, name: optionName }) => ({ id: library_id, name: optionName }))}
              addDisabledReason={createReason}
              getRemoveReason={getRemoveReason}
              removeTitle={intl.formatMessage(messages.removeTitle)}
              describeRemoval={(ids) =>
                intl.formatMessage(messages.removeBody, { count: ids.length, name: libraryName(ids[0] ?? '') })}
              onAdd={(ids) => changeLibraries(ids, addSetsToLibrary)}
              onRemove={(ids) => changeLibraries(ids, removeSetsFromLibrary)}
            />
          )}
        </CollapsibleSection>

        <CollapsibleSection title={intl.formatMessage(documentAssetMessages.details)}>
          {cardStatus}
          {card.data && (
            <div className={styles.dataCard}>
              <h3>{intl.formatMessage(messages.dataCard)}</h3>
              <ValueCardGrid>
                {CARD_FIELDS.map(({ key, label }) => (
                  <ValueCard
                    key={key}
                    title={intl.formatMessage(label)}
                    value={card.data && cardText(card.data, key)}
                    onEdit={() => { setEditing(key); }}
                    editDisabledReason={editReason}
                  />
                ))}
              </ValueCardGrid>
            </div>
          )}
        </CollapsibleSection>
      </div>

      {editedCardField && card.data && (
        <EditTextModal
          field={intl.formatMessage(editedCardField.label)}
          value={cardText(card.data, editedCardField.key)}
          maxLength={editedCardField.maxLength}
          multiline={editedCardField.multiline}
          onSave={async (text) => {
            if (!card.data) { return; }
            card.setData(await patchDataCard(documentSetId, cardUpdate(card.data, editedCardField.key, text)));
            closeDialog();
          }}
          onClose={closeDialog}
        />
      )}
      {editing === 'description' && (
        <EditTextModal
          field={intl.formatMessage(documentAssetMessages.description)}
          value={documentSet?.description}
          maxLength={DESCRIPTION_MAX_LENGTH}
          onSave={async (text) => {
            setDocumentSet(await patchDocumentSet(documentSetId, { description: text }));
            closeDialog();
          }}
          onClose={closeDialog}
        />
      )}
      {editing === 'tags' && (
        <EditTagsModal
          tags={tags}
          onSave={async (newTags) => {
            setDocumentSet(await updateDocumentSetTags(documentSetId, newTags));
            closeDialog();
          }}
          onClose={closeDialog}
        />
      )}
    </AssetPage>
  );
}
