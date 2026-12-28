import type React from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { IconButton, Loading } from '@carbon/react';
import { Information } from '@carbon/icons-react';
import { NotFoundEmptyState } from '@carbon/ibm-products';
import { useIntl } from 'react-intl';
import { useNavigate } from 'react-router-dom';
import { PageLayout } from '@/components';
import { ROUTES } from '@/config';
import { useBreadcrumbActions } from '@/contexts';
import { useTheme } from '@/hooks';
import { getApiError, go } from '@/utils';
import { LoadError } from './LoadError';
import { messages } from './documentAssets.messages';
import styles from './AssetPage.module.scss';

// Carbon's lg breakpoint. Below it the panel lies above the content, so it starts closed.
const WIDE_SCREEN = '(min-width: 66rem)';

interface AssetPageProps {
  /** Name of the asset, or `undefined` until it is loaded. */
  readonly name: string | undefined;
  /** Why the asset could not be loaded. */
  readonly error: unknown;
  readonly onRetry: () => void;
  readonly renderPanel: (onClose: () => void) => React.ReactNode;
  readonly children: React.ReactNode;
}

/** Frame of the library and document set pages: content at the left, "About this asset" panel at the right. */
export function AssetPage({ name, error, onRetry, renderPanel, children }: AssetPageProps): React.JSX.Element {
  const intl = useIntl();
  const navigate = useNavigate();
  const { isDarkMode } = useTheme();
  const { setActions } = useBreadcrumbActions();
  const [panelOpen, setPanelOpen] = useState(() => window.matchMedia(WIDE_SCREEN).matches);
  const infoButtonRef = useRef<HTMLButtonElement>(null);
  const loaded = name !== undefined;

  useEffect(() => {
    if (!loaded) { return undefined; }
    setActions(
      <IconButton
        ref={infoButtonRef}
        kind="ghost"
        size="lg"
        align="bottom-end"
        label={intl.formatMessage(messages.panelTitle)}
        isSelected={panelOpen}
        aria-expanded={panelOpen}
        className={panelOpen ? styles.infoButtonOpen : undefined}
        onClick={() => { setPanelOpen((open) => !open); }}
      >
        <Information size={20} />
      </IconButton>
    );
    return () => { setActions(null); };
  }, [intl, loaded, panelOpen, setActions]);

  const closePanel = useCallback((): void => {
    setPanelOpen(false);
    infoButtonRef.current?.focus();
  }, []);

  if (loaded) {
    return (
      <PageLayout fullBleed>
        <h1 className="cds--visually-hidden">{name}</h1>
        <div className={styles.columns}>
          <div className={styles.content}>{children}</div>
          {panelOpen && renderPanel(closePanel)}
        </div>
      </PageLayout>
    );
  }

  const { status } = getApiError(error);
  // The API answers 400 when the ID in the address is not a UUID.
  if (status === 404 || status === 400) {
    return (
      <PageLayout>
        <NotFoundEmptyState
          illustrationTheme={isDarkMode ? 'dark' : 'light'}
          title={intl.formatMessage(messages.notFoundTitle)}
          subtitle={intl.formatMessage(messages.notFoundSubtitle)}
          action={{
            text: intl.formatMessage(messages.backToLibraries),
            onClick: () => { go(navigate, ROUTES.DOCUMENT_LIBRARIES); },
            kind: 'tertiary',
          }}
        />
      </PageLayout>
    );
  }

  return (
    <PageLayout>
      {error
        ? <LoadError error={error} onRetry={onRetry} />
        : <Loading withOverlay={false} description={intl.formatMessage(messages.loading)} />}
    </PageLayout>
  );
}
