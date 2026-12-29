import type React from 'react';
import { useState } from 'react';
import { Button, TableBatchAction } from '@carbon/react';
import { Add, SubtractAlt } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { DeleteModal, PermissionButtonElement, PermissionTooltip, SharedDataTable } from '@/components/common';
import type { SharedDataTableHeader, SharedDataTableRow } from '@/components/common';
import { useNotify } from '@/hooks';
import { getApiError } from '@/utils';
import { AddAssetsModal } from './AddAssetsModal';
import { messages } from './documentAssets.messages';

interface LinkedAssetsTableProps {
  readonly headers: SharedDataTableHeader[];
  readonly rows: SharedDataTableRow[];
  readonly renderCell: React.ComponentProps<typeof SharedDataTable>['renderCell'];
  readonly searchPlaceholder: string;
  readonly emptyText: string;
  readonly addLabel: string;
  /** Items that can still be added. */
  readonly addOptions: Array<{ id: string; name: string }>;
  readonly addDisabledReason: string | null;
  /** Why the selected rows may not be removed, or `null`. */
  readonly getRemoveReason: (ids: string[]) => string | null;
  readonly removeTitle: string;
  readonly describeRemoval: (ids: string[]) => React.ReactNode;
  /** Both resolve when the change is stored and the rows are up to date. */
  readonly onAdd: (ids: string[]) => Promise<void>;
  readonly onRemove: (ids: string[]) => Promise<void>;
}

/** Table of the document sets of a library, or of the libraries of a document set, with add and remove. */
export function LinkedAssetsTable({
  headers,
  rows,
  renderCell,
  searchPlaceholder,
  emptyText,
  addLabel,
  addOptions,
  addDisabledReason,
  getRemoveReason,
  removeTitle,
  describeRemoval,
  onAdd,
  onRemove,
}: LinkedAssetsTableProps): React.JSX.Element {
  const intl = useIntl();
  const notify = useNotify();
  const [adding, setAdding] = useState(false);
  const [idsToRemove, setIdsToRemove] = useState<string[]>([]);

  const handleRemove = async (): Promise<void> => {
    try {
      await onRemove(idsToRemove);
      setIdsToRemove([]);
    } catch (err) {
      notify.error(intl.formatMessage(messages.removeFailed), {
        subtitle: getApiError(err).message ?? intl.formatMessage(messages.requestFailed),
      });
      throw err;
    }
  };

  const renderBatchActions = (ids: string[]): React.ReactNode => {
    const reason = getRemoveReason(ids);
    return (
      <TableBatchAction
        renderIcon={SubtractAlt}
        iconDescription={intl.formatMessage(messages.removeSelected)}
        disabled={reason !== null}
        onClick={() => { setIdsToRemove(ids); }}
        // eslint-disable-next-line react/jsx-props-no-spreading -- polymorphic props only when disabled
        {...(reason && { as: PermissionButtonElement, permissionReason: reason })}
      >
        {intl.formatMessage(messages.removeSelected)}
      </TableBatchAction>
    );
  };

  return (
    <>
      <SharedDataTable
        headers={headers}
        rows={rows}
        renderCell={renderCell}
        searchable
        searchKeys={['name', 'description']}
        searchPlaceholder={searchPlaceholder}
        emptyState={<p>{emptyText}</p>}
        pageSizes={[10, 20, 50]}
        initialPageSize={10}
        paginated={rows.length > 10}
        renderBatchActions={renderBatchActions}
        renderToolbarActions={() => (
          <PermissionTooltip reason={addDisabledReason} align="top-end">
            <Button
              kind="ghost"
              renderIcon={Add}
              disabled={addDisabledReason !== null}
              onClick={() => { setAdding(true); }}
            >
              {addLabel}
            </Button>
          </PermissionTooltip>
        )}
      />

      {adding && (
        <AddAssetsModal
          title={addLabel}
          options={addOptions}
          onAdd={async (ids) => {
            await onAdd(ids);
            setAdding(false);
          }}
          onClose={() => { setAdding(false); }}
        />
      )}

      <DeleteModal
        open={idsToRemove.length > 0}
        assetType=""
        assetName=""
        wording={{
          title: removeTitle,
          body: describeRemoval(idsToRemove),
          confirm: intl.formatMessage(messages.removeSelected),
          confirming: intl.formatMessage(messages.removing),
        }}
        onCancel={() => { setIdsToRemove([]); }}
        onDelete={handleRemove}
      />
    </>
  );
}
