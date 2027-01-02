import { createContext, useContext, useMemo, type JSX, type ReactNode } from 'react';
import type { ElyraAppData, ElyraController } from '@/types';

export interface PropertiesPanelReadOnlyState {
  readOnly: boolean;
  readOnlyReason: string | null;
}

const PropertiesPanelContext = createContext<PropertiesPanelReadOnlyState | null>(null);

export interface PropertiesPanelProviderProps {
  readOnly: boolean;
  readOnlyReason: string | null;
  children: ReactNode;
}

export function PropertiesPanelProvider({
  readOnly,
  readOnlyReason,
  children,
}: PropertiesPanelProviderProps): JSX.Element {
  const value = useMemo<PropertiesPanelReadOnlyState>(
    () => ({ readOnly, readOnlyReason }),
    [readOnly, readOnlyReason]
  );

  return (
    <PropertiesPanelContext.Provider value={value}>
      {children}
    </PropertiesPanelContext.Provider>
  );
}

/**
 * Resolves the properties panel's read-only state and permission reason.
 *
 * Uses `PropertiesPanelContext` when rendered inside `CommonPropertiesPanel`,
 * and falls back to `controller.getAppData()` (`readOnly` / `readOnlyReason`)
 * when a custom panel is mounted standalone (e.g. in unit tests).
 */
// eslint-disable-next-line react-refresh/only-export-components
export function usePropertiesPanelReadOnly(
  controller?: ElyraController
): PropertiesPanelReadOnlyState {
  const context = useContext(PropertiesPanelContext);
  if (context !== null) {
    return context;
  }

  const appData: ElyraAppData | undefined = controller?.getAppData?.();
  const readOnly = appData?.readOnly === true;
  const rawReason = appData?.readOnlyReason;
  const readOnlyReason =
    typeof rawReason === 'string' && rawReason.trim().length > 0 ? rawReason : null;

  return { readOnly, readOnlyReason };
}
