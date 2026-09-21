/**
 * Hook nhỏ cho một lần đọc API: giữ đủ ba trạng thái (đang tải / có dữ liệu / lỗi) để UI
 * không bao giờ đứng im ở "đang xử lý" mà không nói lý do.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from './client';

export interface ApiResource<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  /** Tải lại; dùng sau khi mutation đổi dữ liệu hoặc khi người dùng bấm "Thử lại". */
  reload: () => void;
}

export function useApiResource<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[],
  refreshIntervalMs?: number
): ApiResource<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let timer = 0;
    setLoading(true);
    setError(null);

    const load = () => loaderRef
      .current(controller.signal)
      .then((result) => {
        if (!active) return;
        setData(result);
        setError(null);
        setLoading(false);
      })
      .catch((cause: unknown) => {
        if (!active || controller.signal.aborted) return;
        setData(null);
        setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
        setLoading(false);
      })
      .finally(() => {
        // Chờ request hoàn tất rồi mới lên lịch; không chồng request khi API chậm.
        if (active && refreshIntervalMs) timer = window.setTimeout(load, refreshIntervalMs);
      });
    void load();

    return () => {
      active = false;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [...deps, attempt, refreshIntervalMs]);

  const reload = useCallback(() => setAttempt((value) => value + 1), []);
  return { data, error, loading, reload };
}
