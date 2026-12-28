import type { DocumentSet } from '@/types';
import { formatBytes } from '@/utils';
import { messages } from './documentAssets.messages';

/** Shown where the API has no value. */
export const MISSING_VALUE = '–';

/** Total size of the documents. The API counts 0 when a set has no size column. */
export const documentSize = (bytes: number | undefined): string => (bytes ? formatBytes(bytes) : MISSING_VALUE);

export const ACL_MESSAGES = {
  true: messages.aclEnabled,
  false: messages.aclDisabled,
  null: messages.aclUnknown,
} as const;

/** Longest texts that the API accepts for a library. */
export const LIBRARY_LIMITS = { description: 2000, purpose: 1024 } as const;

/** Message for the access flag, which is `null` when the API does not know it. */
export const aclMessage = (enabled: boolean | null | undefined): (typeof ACL_MESSAGES)['true' | 'false' | 'null'] =>
  ACL_MESSAGES[`${enabled ?? null}`];

/** Tags of a document set. They live in its free-form metadata, so the type is checked. */
export function documentSetTags({ metadata }: Pick<DocumentSet, 'metadata'>): string[] {
  const { tags } = metadata;
  return Array.isArray(tags) ? tags.filter((tag): tag is string => typeof tag === 'string') : [];
}
