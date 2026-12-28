import type React from 'react';
import styles from './SectionTitle.module.scss';

/** Small heading above a chart or a table inside a section. */
export function SectionTitle({ children }: { readonly children: string }): React.JSX.Element {
  return <h3 className={styles.title}>{children}</h3>;
}
