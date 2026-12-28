import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button } from '@carbon/react';
import { Add } from '@carbon/icons-react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import {
  CancellationReason,
  ChatCustomElement,
  MessageResponseTypes,
  MessageState,
  type ChatInstance,
  type GenericItem,
  type MessageResponse,
  type PublicConfigMessaging,
  type RenderUserDefinedState,
} from '@carbon/ai-chat';
import { useIntl } from 'react-intl';
import { useTheme } from '@/hooks';
import type { AgentResult, AgentStep } from '@/types';
import { runAgent } from './agentRun';
import { errorText, numberCitations, splitSources, stepTitle } from './agentTexts';
import { AnswerSources } from './AnswerSources';
import { messages } from './LibraryChat.messages';
import { SAFE_MARKDOWN_PLUGINS } from './safeMarkdown';
import styles from './LibraryChat.module.scss';

/** Limit of the API. */
const MAX_QUESTION_LENGTH = 2048;

// Every option below is stable, because the chat applies its configuration again when one changes.
const OFF = { isOn: false };
const LAYOUT = { showFrame: false, hasContentMaxWidth: true };
const INPUT = { maxInputCharacters: MAX_QUESTION_LENGTH };
const MARKDOWN = { markdownItPlugins: SAFE_MARKDOWN_PLUGINS };
// Without a handler of our own, the chat writes the session to sessionStorage.
const KEEP_NOTHING = { onStateChange: (): void => undefined };

// The chat draws a message, and with it the steps, only when it has an item.
const NO_ANSWER_YET: GenericItem[] = [{ response_type: MessageResponseTypes.TEXT, text: '' }];

const renderAnswerSources = ({ messageItem }: RenderUserDefinedState): React.ReactNode => {
  const { result } = (messageItem?.user_defined ?? {}) as { result?: AgentResult };
  return result && <AnswerSources result={result} />;
};

interface LibraryChatProps {
  readonly libraryId: string;
  readonly hasDocumentSets: boolean;
}

/** Chat with the agent about one library. The transcript lives in the chat component and is gone with it. */
export function LibraryChat({ libraryId, hasDocumentSets }: LibraryChatProps): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode, theme } = useTheme();
  const [chat, setChat] = useState<ChatInstance | null>(null);
  const activeRun = useRef<AbortController | null>(null);
  /** Whether the view keeps the newest step in sight. Ends as soon as the user touches the chat. */
  const followSteps = useRef(false);

  // The chat does not cancel a request when it is removed from the page.
  useEffect(() => () => { activeRun.current?.abort(); }, []);

  const askAgent = useCallback<NonNullable<PublicConfigMessaging['customSendMessage']>>(
    async (request, { signal }, instance) => {
      const question = ('text' in request.input ? request.input.text ?? '' : '').trim();
      if (!question) { return; }

      const run = new AbortController();
      activeRun.current = run;
      followSteps.current = true;
      signal.addEventListener('abort', () => { run.abort(signal.reason); }, { once: true });

      const responseId = crypto.randomUUID();
      let steps: AgentStep[] = [];

      const show = (state: MessageState, items: GenericItem[]): Promise<void> => {
        const pending = state === MessageState.STREAMING;
        const response: MessageResponse = {
          id: responseId,
          // Lets the chat drop an answer to a question from before a new session.
          request_id: request.id,
          output: { generic: items },
          message_options: {
            reasoning: {
              steps: [
                // Steps without content cannot be closed, so the reason is always in sight.
                ...steps.map((step) => ({ title: stepTitle(intl, step) })),
                ...(pending && !steps.some(({ status }) => status === 'running')
                  ? [{ title: intl.formatMessage(messages.thinking) }]
                  : []),
              ],
            },
          },
        };
        return instance.messaging.upsertMessage(responseId, state, () => response);
      };

      try {
        await show(MessageState.STREAMING, NO_ANSWER_YET);
        const result = await runAgent({
          libraryId,
          question,
          signal: run.signal,
          onSteps: (newSteps) => {
            steps = newSteps;
            void show(MessageState.STREAMING, NO_ANSWER_YET).then(() => {
              if (followSteps.current) { instance.doAutoScroll({ scrollToBottom: 0 }); }
            });
          },
        });
        steps = result.additional_info.agent_trace;
        await show(MessageState.COMPLETE, answerItems(intl, result));
      } catch (error) {
        if (run.signal.aborted) {
          if (signal.reason === CancellationReason.STOP_STREAMING) {
            await show(MessageState.COMPLETE, [
              { response_type: MessageResponseTypes.SYSTEM, title: intl.formatMessage(messages.stopped) },
            ]);
          }
          return;
        }
        await show(MessageState.COMPLETE, [
          { response_type: MessageResponseTypes.INLINE_ERROR, text: errorText(intl, error) },
        ]);
      }
    },
    [intl, libraryId]
  );

  const messaging = useMemo<PublicConfigMessaging>(
    () => ({
      skipWelcome: true,
      // A run can take minutes. The backend ends it.
      messageTimeoutSecs: 0,
      showStopButtonImmediately: true,
      customSendMessage: askAgent,
    }),
    [askAgent]
  );

  const strings = useMemo(
    () => ({
      input_placeholder: intl.formatMessage(messages.placeholder),
      input_ariaLabel: intl.formatMessage(messages.placeholder),
      input_stopResponse: intl.formatMessage(messages.stopButton),
      reasoningSteps_mainLabelOpen: intl.formatMessage(messages.steps),
      reasoningSteps_mainLabelClosed: intl.formatMessage(messages.steps),
    }),
    [intl]
  );

  if (!hasDocumentSets) {
    return (
      <div className={styles.empty}>
        <NoDataEmptyState
          size="sm"
          illustrationTheme={isDarkMode ? 'dark' : 'light'}
          title={intl.formatMessage(messages.noDocumentSets)}
          subtitle={intl.formatMessage(messages.noDocumentSetsHint)}
        />
      </div>
    );
  }

  const stopFollowing = (): void => { followSteps.current = false; };

  // Code blocks of the chat pick their colours by data-theme.
  return (
    <div
      className={styles.chat}
      data-theme={theme}
      onWheel={stopFollowing}
      onTouchMove={stopFollowing}
      onPointerDown={stopFollowing}
      // The Enter that sends a question arrives here after its run has started.
      onKeyDown={({ key }) => { if (key !== 'Enter') { stopFollowing(); } }}
    >
      <div className={styles.bar}>
        <p>{intl.formatMessage(messages.scope)}</p>
        <Button
          kind="ghost"
          size="md"
          renderIcon={Add}
          disabled={!chat}
          onClick={() => { void chat?.messaging.restartConversation(); }}
        >
          {intl.formatMessage(messages.newSession)}
        </Button>
      </div>
      <ChatCustomElement
        className={styles.element ?? ''}
        openChatByDefault
        disableCustomElementMobileEnhancements
        shouldSanitizeHTML
        aiEnabled={false}
        hideAvatar
        assistantName={intl.formatMessage(messages.assistantName)}
        launcher={OFF}
        header={OFF}
        homescreen={OFF}
        layout={LAYOUT}
        input={INPUT}
        markdown={MARKDOWN}
        persistedState={KEEP_NOTHING}
        messaging={messaging}
        strings={strings}
        renderUserDefinedResponse={renderAnswerSources}
        onAfterRender={setChat}
      />
    </div>
  );
}

function answerItems(intl: ReturnType<typeof useIntl>, result: AgentResult): GenericItem[] {
  if (result.additional_info.notes.includes('agent_no_question')) {
    return [{ response_type: MessageResponseTypes.TEXT, text: intl.formatMessage(messages.noQuestion) }];
  }

  const hasSources = result.results.length > 0;
  const text = result.generated_text
    ? numberCitations(result.generated_text, splitSources(result).cited)
    : intl.formatMessage(hasSources ? messages.noAnswerWithSources : messages.noAnswer);

  return [
    { response_type: MessageResponseTypes.TEXT, text },
    ...(hasSources || result.status !== 'success'
      ? [{ response_type: MessageResponseTypes.USER_DEFINED, user_defined: { result } }]
      : []),
  ];
}
