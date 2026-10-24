/**
 * Danh sách task theo trang: trang đầu tự tải lại khi SSE bump revision (invalidation),
 * còn các trang sau chỉ tải khi người dùng bấm "Tải thêm". Trước đây FE kéo TOÀN BỘ
 * trang qua listAllPages mỗi lần revision đổi — mỗi event là một lần đọc lại cả bảng.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { visibleTimeout } from '../lib/pageVisibility';
import { asApiError, ApiError, listTasksPage, TaskView } from './client';
import { reuseItems } from './sameData';

export interface TaskListResource {
  tasks: TaskView[];
  loading: boolean;
  loadingMore: boolean;
  error: ApiError | null;
  /** Còn trang kế tiếp (next_cursor từ API); quyết định nút "Tải thêm". */
  hasMore: boolean;
  reload: () => void;
  loadMore: () => void;
}

export function useTaskList(
  devUser: string,
  deps: readonly unknown[],
  refreshIntervalMs?: number
): TaskListResource {
  const [tasks, setTasks] = useState<TaskView[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const cursorRef = useRef<string | null>(null);
  const generation = useRef(0);
  const moreController = useRef<AbortController | null>(null);
  // Đã có danh sách để hiện: các lần đọc lại (SSE bump revision, reload) chạy ngầm, không bật `loading`
  // để view không thay danh sách bằng "đang tải" rồi hiện lại (giật layout).
  const loadedRef = useRef(false);
  // Lần đọc trước lỗi và lần này chỉ là đọc lại ngầm (SSE bump revision): giữ thông báo lỗi tới khi có kết quả mới, không
  // đổi sang "đang tải" rồi vẽ lại banner (giật, và mất trạng thái của banner như "Đã sao chép"). Đổi người hay bấm "Thử
  // lại" thì xóa lỗi như cũ.
  const errorRef = useRef<ApiError | null>(null);
  errorRef.current = error;
  const lastRead = useRef<{ devUser: string; attempt: number } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let cancelTimer = () => {};
    const background = lastRead.current?.devUser === devUser && lastRead.current.attempt === attempt;
    lastRead.current = { devUser, attempt };
    const keepError = background && errorRef.current !== null;
    if (!loadedRef.current && !keepError) {
      setLoading(true);
      setHasMore(false);
    }
    if (!keepError) setError(null);
    // Bỏ cursor cũ: "Tải thêm" không chạy trong lúc trang đầu đang được đọc lại.
    cursorRef.current = null;
    moreController.current?.abort();
    moreController.current = null;
    setLoadingMore(false);

    const load = () => {
      generation.current += 1;
      moreController.current?.abort();
      moreController.current = null;
      setLoadingMore(false);
      return listTasksPage({ devUser, signal: controller.signal })
      .then((page) => {
        if (!active) return;
        loadedRef.current = true;
        // Trang đầu không đổi (event SSE ở nơi khác): giữ mảng và từng task cũ, view task không render lại.
        setTasks((current) => reuseItems(current, page.items, (task) => task.task_id));
        cursorRef.current = page.next_cursor ?? null;
        setHasMore(Boolean(page.next_cursor));
        setError(null);
        setLoading(false);
      })
      .catch((cause: unknown) => {
        if (!active || controller.signal.aborted) return;
        loadedRef.current = false;
        setTasks([]);
        cursorRef.current = null;
        setHasMore(false);
        setError(asApiError(cause));
        setLoading(false);
      })
      .finally(() => {
        // Chờ request hoàn tất rồi mới lên lịch; không chồng request khi API chậm.
        // Tab trình duyệt ẩn thì chờ tới lúc hiện lại mới đọc tiếp (không poll khi không ai xem).
        if (active && refreshIntervalMs) cancelTimer = visibleTimeout(load, refreshIntervalMs);
      });
    };
    void load();

    return () => {
      active = false;
      generation.current += 1;
      moreController.current?.abort();
      moreController.current = null;
      controller.abort();
      cancelTimer();
    };
  }, [devUser, ...deps, attempt, refreshIntervalMs]);

  const loadMore = useCallback(() => {
    const cursor = cursorRef.current;
    if (!cursor || loading || moreController.current) return;
    const currentGeneration = generation.current;
    const controller = new AbortController();
    moreController.current = controller;
    const valid = () => currentGeneration === generation.current && !controller.signal.aborted;
    setLoadingMore(true);
    listTasksPage({ devUser, cursor, signal: controller.signal })
      .then((page) => {
        if (!valid()) return;
        setTasks((current) => [...new Map([...current, ...page.items].map(task => [task.task_id, task])).values()]);
        cursorRef.current = page.next_cursor ?? null;
        setHasMore(Boolean(page.next_cursor));
      })
      .catch((cause: unknown) => {
        if (!valid()) return;
        setError(asApiError(cause));
      })
      .finally(() => {
        if (!valid()) return;
        moreController.current = null;
        setLoadingMore(false);
      });
  }, [devUser, loading]);

  const reload = useCallback(() => setAttempt((value) => value + 1), []);
  return { tasks, loading, loadingMore, error, hasMore, reload, loadMore };
}
