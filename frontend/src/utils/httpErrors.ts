/** True when `err` is an HTTP error (e.g. an AxiosError) carrying a 409 Conflict response. */
export function isConflictError(err: unknown): boolean {
  return (err as { response?: { status?: number } } | null)?.response?.status === 409;
}

interface ApiErrorBody {
  errors?: Array<{ code?: string; message?: string }>;
}

/** Status, code and message of a failed REST call. All are `undefined` when the server gave no answer. */
export function getApiError(err: unknown): { status?: number; code?: string; message?: string } {
  const response = (err as { response?: { status?: number; data?: ApiErrorBody } } | null)?.response;
  const detail = response?.data?.errors?.[0];
  return { status: response?.status, code: detail?.code, message: detail?.message };
}
