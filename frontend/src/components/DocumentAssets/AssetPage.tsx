import type React from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { IconButton, Loading } from '@carbon/react';
import { Chat, Information } from '@carbon/icons-react';
import { NotFoundEmptyState } from '@carbon/ibm-products';
import { useIntl } from 'react-intl';
import { useNavigate, useParams } from 'react-router-dom';
import { PageLayout } from '@/components';
import { generateRoute, type ProjectTab } from '@/config';
import { useBreadcrumbActions } from '@/contexts';
import { useAppDispatch, useAppSelector, useTheme } from '@/hooks';
import { makeSelectIsProjectCached } from '@/selectors';
import { getProject } from '@/services/api';
import * as projectMapper from '@/services/api/mappers/project-mapper';
import { setProject } from '@/slices/projectsSlice';
import { getApiError, go } from '@/utils';
import { LoadError } from './LoadError';
import { SidePanel } from './SidePanel';
import { messages } from './documentAssets.messages';
import styles from './AssetPage.module.scss';

// Carbon's lg breakpoint. Below it the panel lies above the content, so it starts closed.
const WIDE_SCREEN = '(min-width: 66rem)';

const PANELS = {
  info: { title: messages.panelTitle, Icon: Information },
  chat: { title: messages.chatTitle, Icon: Chat },
} as const;

type PanelName = keyof typeof PANELS;

interface AssetPageProps {
  /** Tab of the project page that lists this kind of asset. */
  readonly projectTab: ProjectTab;
  /** Name of the asset, or `undefined` until it is loaded. */
  readonly name: string | undefined;
  /** Why the asset could not be loaded. */
  readonly error: unknown;
  readonly onRetry: () => void;
  readonly renderPanel: (onClose: () => void) => React.ReactNode;
  /** Content of the chat panel. Without it the page has no chat button. */
  readonly chat?: React.ReactNode;
  readonly children: React.ReactNode;
}

/** Frame of the library and document set pages: content at the left, one panel at the right, opened by the icons above it. */
export function AssetPage({ projectTab, name, error, onRetry, renderPanel, chat, children }: AssetPageProps): React.JSX.Element {
  const intl = useIntl();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const { project_id: projectId = '' } = useParams();
  const isProjectCached = useAppSelector(makeSelectIsProjectCached(projectId));
  const { isDarkMode } = useTheme();
  const { setActions } = useBreadcrumbActions();
  const [openPanel, setOpenPanel] = useState<PanelName | null>(() => (window.matchMedia(WIDE_SCREEN).matches ? 'info' : null));
  // The chat keeps its transcript while another panel is open, so it stays mounted once it was opened.
  const [chatStarted, setChatStarted] = useState(false);
  const [chatExpanded, setChatExpanded] = useState(false);
  const panelButtons = useRef<Partial<Record<PanelName, HTMLButtonElement | null>>>({});
  const hasChat = chat !== undefined;
  const loaded = name !== undefined;

  // After a reload the store has no projects, and the breadcrumb needs the name of this one.
  useEffect(() => {
    if (isProjectCached) { return; }
    getProject(projectId)
      .then(({ data }) => { dispatch(setProject({ projectId: data.project_id, project: projectMapper.fromResponse(data) })); })
      .catch(() => { /* Without the name the breadcrumb leaves the project out. The API client logs the failure. */ });
  }, [dispatch, isProjectCached, projectId]);

  useEffect(() => {
    if (!loaded) { return undefined; }
    const names: PanelName[] = hasChat ? ['info', 'chat'] : ['info'];
    setActions(names.map((panel) => {
      const { title, Icon } = PANELS[panel];
      const isOpen = openPanel === panel;
      return (
        <IconButton
          key={panel}
          ref={(button: HTMLButtonElement | null) => { panelButtons.current[panel] = button; }}
          kind="ghost"
          size="lg"
          align="bottom-end"
          label={intl.formatMessage(title)}
          isSelected={isOpen}
          aria-expanded={isOpen}
          className={isOpen ? styles.openPanelButton : undefined}
          onClick={() => {
            setOpenPanel(isOpen ? null : panel);
            if (panel === 'chat') { setChatStarted(true); }
          }}
        >
          <Icon size={20} />
        </IconButton>
      );
    }));
    return () => { setActions(null); };
  }, [hasChat, intl, loaded, openPanel, setActions]);

  const closePanel = useCallback((panel: PanelName): void => {
    setOpenPanel(null);
    panelButtons.current[panel]?.focus();
  }, []);

  if (loaded) {
    return (
      <PageLayout fullBleed>
        <h1 className="cds--visually-hidden">{name}</h1>
        <div className={styles.columns}>
          <div className={styles.content} hidden={openPanel === 'chat' && chatExpanded}>{children}</div>
          {openPanel === 'info' && renderPanel(() => { closePanel('info'); })}
          {chatStarted && (
            <SidePanel
              title={intl.formatMessage(messages.chatTitle)}
              wide
              hidden={openPanel !== 'chat'}
              expanded={chatExpanded}
              onToggleExpanded={() => { setChatExpanded((expanded) => !expanded); }}
              onClose={() => { closePanel('chat'); }}
            >
              {chat}
            </SidePanel>
          )}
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
            text: intl.formatMessage(messages.backToProject),
            onClick: () => { go(navigate, generateRoute.projectDetail(projectId, projectTab)); },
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
