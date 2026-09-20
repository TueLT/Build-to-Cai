/** Config công khai; không đưa API key hay credential vào VITE_*. */
export function positiveInteger(name: string, raw: string | undefined, fallback: number): number {
  const value = raw === undefined ? fallback : Number(raw);
  if (!Number.isSafeInteger(value) || value <= 0) {
    throw new Error(`${name} phải là số nguyên dương`);
  }
  return value;
}

// Chỉ phục vụ FE polling hiện có; bỏ khi task SSE frontend được triển khai.
export const runtimeConfig = {
  pollIntervalMs: positiveInteger('VITE_CAI_POLL_INTERVAL_MS', import.meta.env.VITE_CAI_POLL_INTERVAL_MS, 3000),
  pollMaxAttempts: positiveInteger('VITE_CAI_POLL_MAX_ATTEMPTS', import.meta.env.VITE_CAI_POLL_MAX_ATTEMPTS, 40),
};
