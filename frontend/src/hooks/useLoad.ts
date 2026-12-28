import { useCallback, useEffect, useRef, useState } from 'react';

interface LoadState<T> {
  data?: T;
  error?: unknown;
  loading: boolean;
}

interface UseLoadReturn<T> extends LoadState<T> {
  /** Loads again and keeps the current data on screen meanwhile. Never rejects: a failure ends up in `error`. */
  reload: () => Promise<void>;
  /** Replaces the data, for example with the answer of an update. */
  setData: (data: T) => void;
}

/**
 * Runs `load` on mount and whenever its identity changes, so wrap it in `useCallback`.
 * An answer that arrives after a newer call, a change of `load` or the unmount is dropped.
 */
export function useLoad<T>(load: () => Promise<T>): UseLoadReturn<T> {
  const [state, setState] = useState<LoadState<T>>({ loading: true });
  const latestCall = useRef(0);

  const reload = useCallback(async (): Promise<void> => {
    latestCall.current += 1;
    const call = latestCall.current;
    setState((prev) => ({ data: prev.data, loading: prev.data === undefined }));
    try {
      const data = await load();
      if (call === latestCall.current) { setState({ data, loading: false }); }
    } catch (error) {
      if (call === latestCall.current) { setState((prev) => ({ data: prev.data, error, loading: false })); }
    }
  }, [load]);

  const setData = useCallback((data: T): void => {
    // A load that is still running would bring back the old data.
    latestCall.current += 1;
    setState({ data, loading: false });
  }, []);

  useEffect(() => {
    setState({ loading: true });
    void reload();
    return () => { latestCall.current += 1; };
  }, [reload]);

  return { ...state, reload, setData };
}
