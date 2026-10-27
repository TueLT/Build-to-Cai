/**
 * Nhịp reconnect SSE và polling dự phòng của web (Spec 177 §2): hằng số giống nhau ở mọi deployment, không đọc VITE_*.
 * Polling chỉ là fallback khi SSE không khả dụng.
 */
export const runtimeConfig = {
  streamReconnectBaseMs: 1000,
  streamReconnectMaxMs: 15000,
  streamReconnectAttempts: 5,
  streamIdleTimeoutMs: 45000,
  pollIntervalMs: 3000,
  pollMaxAttempts: 40,
} as const;
