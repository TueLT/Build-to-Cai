/**
 * Hook nhỏ cho một lần đọc API: giữ đủ ba trạng thái (đang tải / có dữ liệu / lỗi) để UI
 * không bao giờ đứng im ở "đang xử lý" mà không nói lý do.
 *
 * Có `cacheKey` (định danh của dữ liệu, gồm devUser và các bộ lọc — KHÔNG gồm revision) thì chạy theo
 * stale-while-revalidate: dữ liệu đã đọc cho key đó hiện ngay (kể cả sau khi view unmount rồi mount lại
 * khi đổi trang), request chạy ngầm, và `loading` chỉ bật khi chưa có gì để hiện. Nhờ vậy đổi tab/trang
 * hay SSE bump revision không thay nội dung bằng "đang tải" rồi hiện lại (giật layout).
 * Không có `cacheKey`: giữ hành vi cũ, `loading` bật mỗi lần đọc.
 *
 * Cùng `cacheKey` thì các view bắt đầu đọc trong cùng một lượt (mount cùng trang, hay cùng đọc lại khi SSE bump revision)
 * dùng chung một request: trang chính từng gọi cấu hình mỗi agent ba lần vì ba view cùng cần (kiểm tải A7, Spec 150 §7).
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { visibleTimeout } from '../lib/pageVisibility';
import { asApiError, ApiError } from './client';
import { keepIfSame } from './sameData';

export interface ApiResource<T> {
  data: T | null;
  error: ApiError | null;
  /** Chưa có dữ liệu để hiện và đang đọc (có `cacheKey`), hoặc đang đọc (không có `cacheKey`). */
  loading: boolean;
  /** Tải lại; dùng sau khi mutation đổi dữ liệu hoặc khi người dùng bấm "Thử lại". */
  reload: () => void;
}

// Bộ nhớ đệm trong phiên trình duyệt; xóa khi đăng xuất (clearApiResourceCache).
const cache = new Map<string, unknown>();

export function clearApiResourceCache(): void {
  cache.clear();
}

interface InFlight {
  promise: Promise<unknown>;
  controller: AbortController;
  users: number;
  joinable: boolean;
}

// Request đang chạy theo key. Chỉ view vào trong cùng lượt (cùng task: các effect của một lần commit) mới dùng chung, nên
// view đọc lại sau một thay đổi không bao giờ nhận kết quả của request đã bắt đầu trước thay đổi đó.
const inFlight = new Map<string, InFlight>();

function sharedLoad<T>(key: string, signal: AbortSignal, loader: (signal: AbortSignal) => Promise<T>): Promise<T> {
  let entry = inFlight.get(key);
  if (entry === undefined || !entry.joinable) {
    const controller = new AbortController();
    const created: InFlight = { promise: loader(controller.signal), controller, users: 0, joinable: true };
    inFlight.set(key, created);
    setTimeout(() => { created.joinable = false; }, 0);
    const forget = () => { if (inFlight.get(key) === created) inFlight.delete(key); };
    created.promise.then(forget, forget);
    entry = created;
  }
  const shared = entry;
  shared.users += 1;
  // Một view thôi đọc (unmount, đổi key) không hủy request của view khác; view cuối cùng thôi thì hủy hẳn.
  signal.addEventListener('abort', () => {
    shared.users -= 1;
    if (shared.users > 0) return;
    if (inFlight.get(key) === shared) inFlight.delete(key);
    shared.controller.abort();
  }, { once: true });
  return shared.promise as Promise<T>;
}

/**
 * Đọc ngoài hook nhưng dùng chung request của `useApiResource` cùng `cacheKey` khi cả hai bắt đầu trong cùng một lượt:
 * mở thẳng một hội thoại lúc vào app cần danh sách hội thoại mà thanh bên cũng đang đọc (Spec 140 D16).
 */
export function readShared<T>(cacheKey: string, loader: (signal: AbortSignal) => Promise<T>): Promise<T> {
  return sharedLoad(cacheKey, new AbortController().signal, loader);
}

interface Snapshot<T> {
  key: string | undefined;
  data: T | null;
  error: ApiError | null;
}

const cachedSnapshot = <T,>(key: string | undefined): Snapshot<T> => ({
  key,
  data: key !== undefined && cache.has(key) ? (cache.get(key) as T) : null,
  error: null,
});

export function useApiResource<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[],
  refreshIntervalMs?: number,
  cacheKey?: string
): ApiResource<T> {
  const [snapshot, setSnapshot] = useState<Snapshot<T>>(() => cachedSnapshot<T>(cacheKey));
  const [fetching, setFetching] = useState(true);
  const [attempt, setAttempt] = useState(0);

  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const snapshotRef = useRef(snapshot);
  snapshotRef.current = snapshot;

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let cancelTimer = () => {};
    // Đã có dữ liệu để hiện (có `cacheKey`) thì `loading` không phụ thuộc request đang chạy: không bật `fetching`, nên đọc
    // lại mà dữ liệu không đổi (SSE bump revision) không vẽ lại lần nào; trước đó mỗi lần là hai lần vẽ lại cả khung app
    // (Spec 140 D16).
    const shown = snapshotRef.current.key === cacheKey ? snapshotRef.current : cachedSnapshot<T>(cacheKey);
    if (cacheKey === undefined || shown.data === null) setFetching(true);
    // Đã đúng key và không có lỗi thì giữ nguyên object (không render lại chỉ để xóa một lỗi vốn không có).
    setSnapshot((current) => (current.key === cacheKey
      ? (current.error === null ? current : { ...current, error: null })
      : cachedSnapshot<T>(cacheKey)));

    const request = (signal: AbortSignal) => (cacheKey === undefined
      ? loaderRef.current(signal) : sharedLoad(cacheKey, signal, loaderRef.current));
    const load = () => request(controller.signal)
      .then((result) => {
        if (!active) return;
        // Đọc lại (SSE bump revision) mà dữ liệu không đổi: giữ reference cũ để component/useMemo phía dưới bỏ qua.
        setSnapshot((current) => {
          const data = current.key === cacheKey && current.data !== null ? keepIfSame(current.data, result) : result;
          if (cacheKey !== undefined) cache.set(cacheKey, data);
          return current.key === cacheKey && current.data === data && current.error === null
            ? current : { key: cacheKey, data, error: null };
        });
        setFetching(false);
      })
      .catch((cause: unknown) => {
        if (!active || controller.signal.aborted) return;
        // Lỗi (vd. 403 sau khi đổi quyền) thì bỏ bản đệm, không hiện lại dữ liệu cũ ở lần mount sau.
        if (cacheKey !== undefined) cache.delete(cacheKey);
        setSnapshot({
          key: cacheKey, data: null, error: asApiError(cause),
        });
        setFetching(false);
      })
      .finally(() => {
        // Chờ request hoàn tất rồi mới lên lịch; không chồng request khi API chậm.
        // Tab trình duyệt ẩn thì chờ tới lúc hiện lại mới đọc tiếp (không poll khi không ai xem).
        if (active && refreshIntervalMs) cancelTimer = visibleTimeout(load, refreshIntervalMs);
      });
    void load();

    return () => {
      active = false;
      controller.abort();
      cancelTimer();
    };
  }, [...deps, cacheKey, attempt, refreshIntervalMs]);

  const reload = useCallback(() => setAttempt((value) => value + 1), []);
  // Key vừa đổi (effect chưa chạy): dùng bản đệm của key mới, chưa có thì coi như đang đọc —
  // không để lọt một khung hình "rỗng" hay dữ liệu của key cũ.
  const keyChanged = snapshot.key !== cacheKey;
  const current = keyChanged ? cachedSnapshot<T>(cacheKey) : snapshot;
  const inFlight = fetching || keyChanged;
  const loading = cacheKey === undefined ? inFlight : inFlight && current.data === null && current.error === null;
  return { data: current.data, error: current.error, loading, reload };
}
