import type React from 'react';
import { useMemo } from 'react';
import { CirclePackChart } from '@carbon/charts-react';
import '@carbon/charts-react/styles.min.css';
import { useTheme } from '@/hooks';
import type { LibraryDocumentSet } from '@/types';
import { SectionTitle } from './SectionTitle';
import styles from './DocumentSetsChart.module.scss';

const MAX_CIRCLES = 10;

interface DocumentSetsChartProps {
  readonly title: string;
  readonly documentSets: LibraryDocumentSet[];
}

/** One circle per document set, sized by documents, for the ten largest. Renders nothing when all are empty. */
export function DocumentSetsChart({ title, documentSets }: DocumentSetsChartProps): React.JSX.Element | null {
  const { isDarkMode } = useTheme();

  const data = useMemo(
    () => documentSets
      .map(({ id, name, documents }) => ({ name: name ?? id, value: documents?.count ?? 0 }))
      .filter(({ value }) => value > 0)
      .sort((a, b) => b.value - a.value)
      .slice(0, MAX_CIRCLES),
    [documentSets]
  );

  const options = useMemo(
    () => ({
      height: '25rem',
      theme: isDarkMode ? 'g100' : 'white',
      toolbar: { enabled: false },
      legend: { orientation: 'vertical', position: 'left', clickable: false, truncation: { threshold: 32, numCharacter: 30 } },
    }) as React.ComponentProps<typeof CirclePackChart>['options'],
    [isDarkMode]
  );

  if (data.length === 0) { return null; }
  return (
    <>
      <SectionTitle>{title}</SectionTitle>
      <div className={styles.chart}>
        <CirclePackChart data={data} options={options} />
      </div>
    </>
  );
}
