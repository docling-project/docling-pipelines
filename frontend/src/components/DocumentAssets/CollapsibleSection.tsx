import type React from 'react';
import { useId, useState } from 'react';
import { ChevronDown, ChevronUp } from '@carbon/icons-react';
import styles from './CollapsibleSection.module.scss';

interface CollapsibleSectionProps {
  readonly title: string;
  readonly children: React.ReactNode;
}

/** Page section with a large heading that opens and closes it. Starts open. */
export function CollapsibleSection({ title, children }: CollapsibleSectionProps): React.JSX.Element {
  const [open, setOpen] = useState(true);
  const contentId = useId();
  const Chevron = open ? ChevronUp : ChevronDown;

  return (
    <section className={styles.section}>
      <h2 className={styles.heading}>
        <button
          type="button"
          className={styles.toggle}
          aria-expanded={open}
          aria-controls={contentId}
          onClick={() => { setOpen(!open); }}
        >
          <Chevron size={20} />
          {title}
        </button>
      </h2>
      <div id={contentId} hidden={!open}>{children}</div>
    </section>
  );
}
