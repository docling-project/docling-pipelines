import type { ChatInstance } from '@carbon/ai-chat';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { LibraryChat } from '@/components/LibraryChat';
import type { AgentResult, AgentStep } from '@/types';
import { renderWithProviders } from '../../../utils/renderWithProviders';

// jsdom has no constructable style sheets, which the chat needs to start.
vi.hoisted(() => {
  document.adoptedStyleSheets = [];
  Object.defineProperty(ShadowRoot.prototype, 'adoptedStyleSheets', { value: [], writable: true });
  CSSStyleSheet.prototype.replaceSync = () => undefined;
  Element.prototype.scrollTo = () => undefined;
});

const api = vi.hoisted(() => ({ startAgentRun: vi.fn(), pollAgentRun: vi.fn() }));
vi.mock('@/services/api', () => api);

// The real chat, whose instance the tests use to send, because jsdom cannot type into its editor.
const chat = vi.hoisted(() => ({ instance: undefined as unknown }));
vi.mock('@carbon/ai-chat', async (importOriginal) => {
  const original = await importOriginal<typeof import('@carbon/ai-chat')>();
  const { createElement } = await import('react');
  const RealChat = original.ChatCustomElement;
  return {
    ...original,
    ChatCustomElement: (props: Parameters<typeof RealChat>[0]) => createElement(RealChat, {
      ...props,
      onAfterRender: (instance: ChatInstance) => {
        chat.instance = instance;
        return props.onAfterRender?.(instance);
      },
    }),
  };
});

const HOSTILE = '<img src="https://evil.example/tag.png" onerror="alert(1)"><script>alert(2)</script>'
  + ' ![x](https://evil.example/md.png) [click](https://evil.example/link) www.evil.example **bold**';

const step = (overrides: Partial<AgentStep> = {}): AgentStep => ({
  action: 'search_text', reason: null, status: 'done', result_count: 3, document_count: 1, ...overrides,
});

const result = (overrides: Partial<AgentResult> = {}): AgentResult => ({
  status: 'success',
  execution_time: 48_200,
  generated_text: 'It is the bearing.',
  results: [],
  additional_info: { notes: [], agent_trace: [step()], cited_documents: [] },
  ...overrides,
});

const pending = (...steps: AgentStep[]): unknown =>
  ({ done: false, pending: { query_id: 'q', status: 'pending', agent_trace: steps } });
const finished = (value: AgentResult): unknown => ({ done: true, result: value });
const apiError = (status: number, code: string): unknown => ({ response: { status, data: { errors: [{ code }] } } });

/** All elements of the page, including those in shadow roots. */
function allElements(root: ParentNode = document): Element[] {
  return [...root.querySelectorAll('*')].flatMap((element) =>
    [element, ...(element.shadowRoot ? allElements(element.shadowRoot) : [])]);
}

const pageText = (): string =>
  allElements()
    .filter((element) => !['STYLE', 'SCRIPT'].includes(element.tagName))
    .flatMap((element) => [...element.childNodes])
    .filter((node) => node.nodeType === Node.TEXT_NODE)
    .map((node) => node.textContent)
    .join('')
    .replace(/\s+/g, ' ');

const seeText = (text: string): Promise<void> =>
  waitFor(() => { expect(pageText()).toContain(text); }, { timeout: 5000 });

const remoteElements = (): Element[] =>
  allElements().filter((element) =>
    element.matches('img, script[src], iframe, object, embed, [onerror]') || /url\(/.test(element.getAttribute('style') ?? ''));
const linkTargets = (): Array<string | null> =>
  allElements().filter((element) => element.matches('a[href]')).map((element) => element.getAttribute('href'));

async function renderChat(): Promise<{ unmount: () => void }> {
  chat.instance = undefined;
  const view = renderWithProviders(<LibraryChat libraryId="lib-1" hasDocumentSets />);
  await waitFor(() => { expect(chat.instance).toBeDefined(); }, { timeout: 5000 });
  return view;
}

const ask = (question: string): void => {
  act(() => { void (chat.instance as ChatInstance).send(question); });
};

describe('LibraryChat', { timeout: 15000 }, () => {
  beforeEach(() => { api.startAgentRun.mockResolvedValue('q'); });
  afterEach(() => { Object.values(api).forEach((mock) => mock.mockReset()); });

  it('shows the running step with its reason, then the answer', async () => {
    api.pollAgentRun
      .mockResolvedValueOnce(pending())
      .mockResolvedValueOnce(pending(step({ action: 'query_tables', status: 'running', reason: 'Count the parts' })))
      .mockResolvedValue(finished(result()));
    await renderChat();
    ask('Why the noise?');
    await seeText('Thinking');
    await seeText('Count the parts');
    await seeText('It is the bearing.');

    // The step gave no reason, so its action takes that place.
    const search = screen.getByText('Search the documents');
    expect(search).not.toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '1 step in 48 seconds' }));
    expect(search).toBeVisible();
    expect(screen.getByText('3 passages')).toBeVisible();
    expect(api.startAgentRun).toHaveBeenCalledWith('lib-1', 'Why the noise?', expect.anything());
    expect(sessionStorage).toHaveLength(0);
    expect(JSON.stringify(localStorage)).not.toContain('noise');
  });

  it('keeps the newest step in sight until the user touches the chat', async () => {
    api.pollAgentRun.mockResolvedValue(pending(step({ status: 'running' })));
    const { unmount } = await renderChat();
    const scroll = vi.spyOn(chat.instance as ChatInstance, 'doAutoScroll');
    const followed = (): number => scroll.mock.calls.filter(([options]) => options?.scrollToBottom === 0).length;
    ask('Question');
    const inside = screen.getByRole('button', { name: 'New session' });
    fireEvent.keyDown(inside, { key: 'Enter' });
    await waitFor(() => { expect(followed()).toBeGreaterThan(0); }, { timeout: 5000 });
    fireEvent.wheel(inside);
    const before = followed();
    const polls = api.pollAgentRun.mock.calls.length;
    await waitFor(() => { expect(api.pollAgentRun.mock.calls.length).toBeGreaterThan(polls + 1); }, { timeout: 5000 });
    expect(followed()).toBe(before);
    unmount();
  });

  it('keeps an unknown action and thinks between two steps', async () => {
    api.pollAgentRun.mockResolvedValue(pending(step({ action: 'brand_new', result_count: null })));
    const { unmount } = await renderChat();
    ask('Question');
    await seeText('Work on the question');
    expect(pageText()).toContain('Thinking');
    unmount();
  });

  it('shows a hostile reason as plain text', async () => {
    api.pollAgentRun.mockResolvedValue(pending(step({ status: 'running', reason: HOSTILE })));
    const { unmount } = await renderChat();
    ask('Question');
    // The whole reason is there, character by character.
    await seeText(HOSTILE);
    expect(remoteElements()).toEqual([]);
    expect(linkTargets()).toEqual([]);
    unmount();
  });

  it('shows hostile document names, passages, cells and statements as plain text', async () => {
    api.pollAgentRun.mockResolvedValue(finished(result({
      results: [
        { source: 'vector', data: [{ document_id: 'd', document_name: HOSTILE, text: HOSTILE }] },
        { source: 'sql', data: { columns: ['part'], rows: [[HOSTILE]] }, metadata: { statement: HOSTILE } },
      ],
    })));
    await renderChat();
    ask('Question');
    await waitFor(() => { expect(pageText().split(HOSTILE)).toHaveLength(5); });
    expect(remoteElements()).toEqual([]);
    expect(linkTargets()).toEqual([]);
  });

  it('loads and runs nothing from an answer, and keeps only http and https links', async () => {
    const answer = [
      HOSTILE,
      'Styled{style="background:url(https://evil.example/a.png)" onclick="alert(1)"}',
      '![ref][1]',
      '<style>*{background:url(https://evil.example/css.png)}</style>',
      '[js](javascript:alert(1)) [data](data:text/html,x) [mail](mailto:a@evil.example) [local](/api/x)',
      '[good](https://example.com/ok)',
      '[1]: https://evil.example/ref.png',
    ].join('\n\n');
    api.pollAgentRun.mockResolvedValue(finished(result({ generated_text: answer })));
    await renderChat();
    ask('Question');
    await seeText('good');
    expect(remoteElements()).toEqual([]);
    expect(linkTargets()).toContain('https://example.com/ok');
    expect(linkTargets().filter((href) => !/^https?:\/\//.test(href ?? ''))).toEqual([]);
    expect(allElements().filter((element) => element.hasAttribute('onclick'))).toEqual([]);
  });

  it('marks a partial result and lists its sources', async () => {
    api.pollAgentRun.mockResolvedValue(finished(result({
      status: 'partial',
      generated_text: 'See [doc:d1].',
      results: [{ source: 'vector', data: [{ document_id: 'd1', document_name: 'manual.pdf', text: 'Text' }] }],
      additional_info: {
        notes: ['acl_protected_store_skipped'],
        agent_trace: [],
        cited_documents: [{ document_id: 'd1', document_name: 'manual.pdf' }],
      },
    })));
    await renderChat();
    ask('Question');
    await seeText('See [manual.pdf].');
    expect(await screen.findByText('This result is incomplete')).toBeInTheDocument();
    expect(screen.getByText(/protected by access control/)).toBeInTheDocument();
    expect(screen.getByText('manual.pdf')).toBeInTheDocument();
  });

  it('does not call an answer incomplete that only lost a citation', async () => {
    api.pollAgentRun.mockResolvedValue(finished(result({
      status: 'partial',
      additional_info: { notes: ['agent_citation_removed'], agent_trace: [], cited_documents: [] },
    })));
    await renderChat();
    ask('Question');
    expect(await screen.findByText('Check this answer against its sources', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByText('This result is incomplete')).not.toBeInTheDocument();
  });

  it('shows why a table was queried, its readable columns, and its SQL in a tab', async () => {
    api.pollAgentRun.mockResolvedValue(finished(result({
      results: [{
        source: 'sql',
        data: { columns: ['id', 'entity_investor_name', 'entity_email'], rows: [['37edcce7', 'Meera Joshi', null]] },
        metadata: { statement: 'SELECT * FROM statements' },
      }],
      additional_info: { notes: [], agent_trace: [step({ action: 'query_tables', reason: 'Find the investor' })], cited_documents: [] },
    })));
    await renderChat();
    ask('Who invests?');
    await seeText('Investor name');
    // Once in the list of steps and once as the title of the source.
    expect(screen.getAllByText('Find the investor')).toHaveLength(2);
    expect(pageText()).toContain('Meera Joshi');
    expect(pageText()).not.toContain('37edcce7');
    expect(pageText()).not.toContain('Email');

    fireEvent.click(screen.getByRole('tab', { name: 'SQL', hidden: true }));
    expect(screen.getByText('SELECT * FROM statements')).toBeInTheDocument();
  });

  it('answers a greeting with one line', async () => {
    api.pollAgentRun.mockResolvedValue(finished(result({
      status: 'partial',
      generated_text: null,
      additional_info: { notes: ['agent_no_question', 'sql_target_invalid'], agent_trace: [], cited_documents: [] },
    })));
    await renderChat();
    ask('hi');
    await seeText('What would you like to know about the documents in this library?');
    expect(screen.queryByText('This result is incomplete')).not.toBeInTheDocument();
  });

  it('explains that the agent is turned off and accepts another question', async () => {
    api.startAgentRun.mockRejectedValueOnce(apiError(501, 'retrieval_agent_disabled'));
    api.pollAgentRun.mockResolvedValue(finished(result()));
    await renderChat();
    ask('First');
    await seeText('An administrator has to turn it on');
    ask('Second');
    await seeText('It is the bearing.');
  });

  it('drops a late answer after a new session', async () => {
    let answer: (value: unknown) => void = () => undefined;
    api.pollAgentRun.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    await renderChat();
    ask('Old question');
    await waitFor(() => { expect(api.pollAgentRun).toHaveBeenCalled(); });
    await userEvent.click(screen.getByRole('button', { name: 'New session' }));
    await waitFor(() => { expect(pageText()).not.toContain('Old question'); });
    await act(async () => {
      answer(finished(result()));
      await new Promise((resolve) => { setTimeout(resolve, 200); });
    });
    expect(pageText()).not.toContain('It is the bearing.');
  });

  it('stops polling when it leaves the page', async () => {
    api.pollAgentRun.mockResolvedValue(pending());
    const { unmount } = await renderChat();
    ask('Question');
    await waitFor(() => { expect(api.pollAgentRun).toHaveBeenCalled(); });
    unmount();
    const signal = api.pollAgentRun.mock.calls[0]?.[1] as AbortSignal;
    expect(signal.aborted).toBe(true);
  });

  it('shows a hint instead of the input without document sets', () => {
    renderWithProviders(<LibraryChat libraryId="lib-1" hasDocumentSets={false} />);
    expect(screen.getAllByText('This library has no document sets yet')).not.toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'New session' })).not.toBeInTheDocument();
  });
});
