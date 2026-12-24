import { describe, it, expect, vi } from 'vitest';
import { server } from '../../../../mocks/server';
import { http, HttpResponse } from 'msw';
import { getOperatorMetadata, enrichFlowFeatures, getProviderModels } from '@/services/api/actions/operator-actions';
import { OPERATOR_ERROR_CODES } from '@/constants/operators';
import { operatorsFixture } from '../../../../mocks/fixtures/operator.fixture';

describe('operator-actions', () => {
  describe('getOperatorMetadata', () => {
    it('happy path: dispatches clearError, setLoading(true), and setOperatorMetadata with fetched data', async () => {
      const dispatch = vi.fn();
      await getOperatorMetadata(dispatch);
      expect(dispatch).toHaveBeenCalledTimes(3);
      expect(dispatch.mock.calls[0]?.[0]).toEqual({ type: 'operators/clearError' });
      expect(dispatch.mock.calls[1]?.[0]).toEqual({ type: 'operators/setLoading', payload: true });
      expect(dispatch.mock.calls[2]?.[0]).toEqual({
        type: 'operators/setOperatorMetadata',
        payload: operatorsFixture,
      });
    });

    it('dispatches an empty metadata map when the response body is null', async () => {
      server.use(
        http.get('/api/fetchOperatorMetadata', () => HttpResponse.json(null))
      );
      const dispatch = vi.fn();
      await getOperatorMetadata(dispatch);
      expect(dispatch).toHaveBeenLastCalledWith({
        type: 'operators/setOperatorMetadata',
        payload: {},
      });
    });

    it('does not throw on network error (absorbed) and dispatches setError with error code', async () => {
      server.use(
        http.get('/api/fetchOperatorMetadata', () => HttpResponse.error())
      );
      const dispatch = vi.fn();
      await expect(getOperatorMetadata(dispatch)).resolves.toBeUndefined();
      expect(dispatch).toHaveBeenCalledTimes(3);
      expect(dispatch.mock.calls[0]?.[0]).toEqual({ type: 'operators/clearError' });
      expect(dispatch.mock.calls[1]?.[0]).toEqual({ type: 'operators/setLoading', payload: true });
      expect(dispatch.mock.calls[2]?.[0]).toEqual({
        type: 'operators/setError',
        payload: OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED,
      });
    });

    it('clears previous error and sets loading to true when re-fetching on remount after failure', async () => {
      // First fetch fails
      server.use(
        http.get('/api/fetchOperatorMetadata', () => HttpResponse.error())
      );
      const dispatch = vi.fn();
      await getOperatorMetadata(dispatch);
      expect(dispatch).toHaveBeenLastCalledWith({
        type: 'operators/setError',
        payload: OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED,
      });

      // Second fetch (remount) succeeds: verify clearError and setLoading are dispatched first
      dispatch.mockClear();
      server.resetHandlers();
      const pending = getOperatorMetadata(dispatch);

      // Before the request resolves: the previous error is cleared and loading is true
      expect(dispatch).toHaveBeenCalledTimes(2);
      expect(dispatch.mock.calls[0]?.[0]).toEqual({ type: 'operators/clearError' });
      expect(dispatch.mock.calls[1]?.[0]).toEqual({ type: 'operators/setLoading', payload: true });

      await pending;

      expect(dispatch).toHaveBeenLastCalledWith({
        type: 'operators/setOperatorMetadata',
        payload: operatorsFixture,
      });
    });
  });

  describe('enrichFlowFeatures', () => {
    it('happy path: returns enriched pipeline response', async () => {
      const res = await enrichFlowFeatures({ nodes: [] });
      expect(res.data).toBeDefined();
    });

    it('throws on network error', async () => {
      server.use(
        http.post('/api/enrichFlowFeatures', () => HttpResponse.error())
      );
      await expect(enrichFlowFeatures({})).rejects.toThrow();
    });
  });

  describe('getProviderModels', () => {
    it('happy path: returns models for provider', async () => {
      const data = await getProviderModels('ollama');
      expect(data.provider).toBe('ollama');
      expect(Array.isArray(data.models)).toBe(true);
    });

    it('throws on 4xx', async () => {
      server.use(
        http.get('/api/providers/:provider/models', () =>
          HttpResponse.json({ detail: 'Provider not found' }, { status: 404 })
        )
      );
      await expect(getProviderModels('unknown')).rejects.toBeDefined();
    });
  });
});
