import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useLoad } from '@/hooks';

describe('useLoad', () => {
  it('loads, keeps the data when a reload fails, and reports the error', async () => {
    const load = vi.fn().mockResolvedValueOnce('first').mockRejectedValueOnce(new Error('down'));
    const { result } = renderHook(() => useLoad<string>(load));
    expect(result.current.loading).toBe(true);
    await waitFor(() => { expect(result.current.data).toBe('first'); });

    await act(() => result.current.reload());

    expect(result.current).toMatchObject({ data: 'first', loading: false, error: new Error('down') });
  });

  it('drops the answer of an earlier load', async () => {
    let answerSlow: (value: string) => void = () => undefined;
    const slow = (): Promise<string> => new Promise((resolve) => { answerSlow = resolve; });
    const fast = (): Promise<string> => Promise.resolve('fast');
    const { result, rerender } = renderHook(({ load }) => useLoad(load), { initialProps: { load: slow } });

    rerender({ load: fast });
    await waitFor(() => { expect(result.current.data).toBe('fast'); });
    await act(async () => { answerSlow('slow'); await Promise.resolve(); });

    expect(result.current.data).toBe('fast');
  });

  it('does not let a running load overwrite data that was set', async () => {
    let answer: (value: string) => void = () => undefined;
    const load = vi.fn(() => new Promise<string>((resolve) => { answer = resolve; }));
    const { result } = renderHook(() => useLoad(load));

    act(() => { result.current.setData('updated'); });
    await act(async () => { answer('old'); await Promise.resolve(); });

    expect(result.current.data).toBe('updated');
  });
});
