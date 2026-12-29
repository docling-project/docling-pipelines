import type React from 'react';
import { PreloadLink } from '@/components/common';
import type { SharedDataTableRow } from '@/components/common';
import { TagList } from './TagList';

/** Cell renderer for tables of libraries or document sets: the name links to the item, tags are drawn as tags. */
export const renderAssetCell =
  (routeTo: (id: string) => string) =>
  (cell: { value: React.ReactNode; info: { header: string } }, row: SharedDataTableRow): React.ReactNode => {
    if (cell.info.header === 'name') {
      return <PreloadLink to={routeTo(row.id)} className="cds--link">{cell.value}</PreloadLink>;
    }
    if (cell.info.header === 'tags') { return <TagList tags={row.tags as string[]} />; }
    return undefined;
  };
