import type { RootState } from '@/store';

/** Name of an opened document library or document set, or `undefined` until its page has loaded it. */
export const makeSelectDocumentAssetName =
  (assetId: string | null | undefined) =>
  (state: RootState): string | undefined =>
    assetId ? state.documentAssets.names[assetId] : undefined;
