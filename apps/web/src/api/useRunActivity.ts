/**
 * Dòng hoạt động của một cây run (Spec 025). Nguồn dữ liệu là `GET /runs/{id}/activity` (bền, theo quyền đọc run):
 * đọc lại khi SSE báo có bước mới trong cây (`subscribeActivity`, gom nhịp), khi workspace invalidate (ready/reset),
 * và theo nhịp polling khi SSE không sống (fallback) trong lúc run còn chạy. Tải lại trang dựng lại đủ từ GET.
 *
 * Tóm tắt suy nghĩ đang sinh (`run.reasoning_delta`) là phần TẠM theo từng bước (`run_id` + `step_no`): hụt seq hay
 * mất kết nối thì bỏ; bước xong thì bản đã lưu trong GET thay thế.
 */
import { useEffect, useRef, useState } from 'react';
import { ApiError, getRunActivity, POLL_INTERVAL_MS, type RunActivityView } from './client';
import { useStreamUpdates, type ReasoningDelta } from './useWorkspaceStream';

export interface ReasoningDraft {
  streamId: string;
  nextSeq: number;
  text: string;
  /** Hụt seq hoặc vào giữa stream: không hiển thị phần tạm, chờ bản đã lưu. */
  broken: boolean;
  done: boolean;
}
/** Khóa `${run_id}:${step_no}`. */
export type ReasoningDrafts = Record<string, ReasoningDraft>;

export const reasoningKey = (runId: string, stepNo: number) => `${runId}:${stepNo}`;
/** Gom nhiều event liên tiếp (bước bắt đầu/xong, tool…) thành một lần đọc lại. */
export const ACTIVITY_REFRESH_DEBOUNCE_MS = 200;

export function applyReasoningDelta(drafts: ReasoningDrafts, delta: ReasoningDelta): ReasoningDrafts {
  const key = reasoningKey(delta.run_id, delta.step_no);
  const current = drafts[key];
  const draft: ReasoningDraft = !current || current.streamId !== delta.stream_id
    ? { streamId: delta.stream_id, nextSeq: 0, text: '', broken: delta.seq !== 0, done: false }
    : { ...current };
  if (!draft.broken) {
    if (delta.seq === draft.nextSeq) {
      draft.text += delta.delta;
      draft.nextSeq += 1;
    } else {
      draft.broken = true;
    }
  }
  if (delta.done) draft.done = true;
  return { ...drafts, [key]: draft };
}

/** `enabled = false`: không đọc gì (khối hoạt động thu gọn của cây không chạy — Spec 054 chỉ đọc khi cần dòng sống). */
export function useRunActivity(rootRunId: string, devUser: string, active: boolean, enabled = true) {
  const { revision, status, subscribeActivity, subscribeReasoningDeltas } = useStreamUpdates();
  const [view, setView] = useState<RunActivityView | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [drafts, setDrafts] = useState<ReasoningDrafts>({});
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => {
    setView(null); setError(null); setDrafts({});
  }, [rootRunId, devUser]);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    getRunActivity(rootRunId, { devUser, signal: controller.signal })
      .then((next) => { setView(next); setError(null); })
      .catch((cause) => {
        if (controller.signal.aborted || (cause instanceof DOMException && cause.name === 'AbortError')) return;
        const failure = cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
        setError(failure);
        // Mất quyền đọc run: bỏ dòng hoạt động đang giữ.
        if (['forbidden', 'not_found', 'unauthenticated'].includes(failure.kind)) setView(null);
      });
    return () => controller.abort();
  }, [rootRunId, devUser, revision, refresh, active, enabled]);

  useEffect(() => {
    const schedule = () => {
      if (timer.current !== undefined) return;
      timer.current = setTimeout(() => { timer.current = undefined; setRefresh((value) => value + 1); },
        ACTIVITY_REFRESH_DEBOUNCE_MS);
    };
    const unsubscribe = subscribeActivity((signal) => {
      if (signal.kind === 'reset' || signal.rootRunId === rootRunId) schedule();
    });
    return () => { unsubscribe(); clearTimeout(timer.current); timer.current = undefined; };
  }, [subscribeActivity, rootRunId]);

  useEffect(() => subscribeReasoningDeltas((event) => {
    if (event.kind === 'reset') { setDrafts({}); return; }
    if (event.delta.root_run_id !== rootRunId) return;
    setDrafts((current) => applyReasoningDelta(current, event.delta));
  }), [subscribeReasoningDeltas, rootRunId]);

  // Không có SSE sống: đọc lại theo nhịp polling trong lúc run còn chạy.
  useEffect(() => {
    if (!enabled || !active || status === 'live') return;
    const interval = setInterval(() => setRefresh((value) => value + 1), POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [active, status, enabled]);

  return { view, error, drafts };
}
