/** Config công khai; không đưa API key hay credential vào VITE_*. */
export function positiveInteger(name: string, raw: string | undefined, fallback: number): number {
  const value = raw === undefined ? fallback : Number(raw);
  if (!Number.isSafeInteger(value) || value <= 0) {
    throw new Error(`${name} phải là số nguyên dương`);
  }
  return value;
}

// Polling chỉ là fallback khi SSE không khả dụng.
export const runtimeConfig = {
  streamReconnectBaseMs: positiveInteger('VITE_CAI_STREAM_RECONNECT_BASE_MS', import.meta.env.VITE_CAI_STREAM_RECONNECT_BASE_MS, 1000),
  streamReconnectMaxMs: positiveInteger('VITE_CAI_STREAM_RECONNECT_MAX_MS', import.meta.env.VITE_CAI_STREAM_RECONNECT_MAX_MS, 15000),
  streamReconnectAttempts: positiveInteger('VITE_CAI_STREAM_RECONNECT_ATTEMPTS', import.meta.env.VITE_CAI_STREAM_RECONNECT_ATTEMPTS, 5),
  streamIdleTimeoutMs: positiveInteger('VITE_CAI_STREAM_IDLE_TIMEOUT_MS', import.meta.env.VITE_CAI_STREAM_IDLE_TIMEOUT_MS, 45000),
  pollIntervalMs: positiveInteger('VITE_CAI_POLL_INTERVAL_MS', import.meta.env.VITE_CAI_POLL_INTERVAL_MS, 3000),
  pollMaxAttempts: positiveInteger('VITE_CAI_POLL_MAX_ATTEMPTS', import.meta.env.VITE_CAI_POLL_MAX_ATTEMPTS, 40),
};
