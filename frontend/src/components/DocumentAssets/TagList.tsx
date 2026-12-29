import type React from 'react';
import { Tag } from '@carbon/react';
import styles from './TagList.module.scss';

/** Tags next to each other. */
export function TagList({ tags }: { readonly tags: string[] }): React.JSX.Element {
  return (
    <div className={styles.tags}>
      {tags.map((tag) => <Tag key={tag} type="gray" size="sm">{tag}</Tag>)}
    </div>
  );
}
