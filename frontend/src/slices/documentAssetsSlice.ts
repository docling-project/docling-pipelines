import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type { DocumentAssetsState } from '@/types';

const initialState: DocumentAssetsState = { names: {} };

/** Names of the opened document libraries and document sets by ID. The breadcrumb reads them. */
const documentAssetsSlice = createSlice({
  name: 'documentAssets',
  initialState,
  reducers: {
    setAssetName: (state, action: PayloadAction<{ id: string; name: string }>) => {
      state.names[action.payload.id] = action.payload.name;
    },
  },
});

export const { setAssetName } = documentAssetsSlice.actions;

export default documentAssetsSlice.reducer;
