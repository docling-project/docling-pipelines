import type { MarkdownItPlugin } from '@carbon/ai-chat';

const HTTP_URL = /^https?:\/\//i;

/** The part of markdown-it that is used here. The package comes with the chat and has no types installed. */
interface MarkdownIt {
  set: (options: { html: boolean }) => void;
  disable: (rule: string) => void;
  core: { ruler: { disable: (rule: string) => void } };
  validateLink: (url: string) => boolean;
}

/**
 * Makes the Markdown of an answer harmless, because it can repeat text from any document:
 * - HTML is shown as text.
 * - Images stay unloaded. The address could carry document text to another server.
 * - `{...}` attributes are off. A style could load an image, too.
 * - Only http and https links work.
 */
const safeMarkdown = (md: MarkdownIt): void => {
  md.set({ html: false });
  md.disable('image');
  md.core.ruler.disable('curly_attributes');
  // eslint-disable-next-line no-param-reassign -- the documented way to restrict links
  md.validateLink = (url) => HTTP_URL.test(url);
};

/** The chat caches its parser by the identity of this array, so keep it stable. */
export const SAFE_MARKDOWN_PLUGINS: MarkdownItPlugin[] = [safeMarkdown];

/** Escapes a text for a place that the chat renders as Markdown, so that it is shown character by character. */
export const escapeMarkdown = (text: string): string =>
  text
    .replace(/[!-/:-@[-`{-~]/g, '\\$&')
    // Four spaces at the start of a line would make a code block.
    .replace(/^[ \t]+/gm, '');
