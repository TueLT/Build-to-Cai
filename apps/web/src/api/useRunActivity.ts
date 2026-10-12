/**
 * Dòng hoạt động của một cây run (Spec 025). Nguồn dữ liệu là `GET /runs/{id}/activity` (bền, theo quyền đọc run):
 * đọc lại khi SSE báo có bước mới trong cây (`subscribeActivity`, gom nhịp), khi workspace invalidate (ready/reset),
 * và theo nhịp polling khi SSE không sống (fallback) trong lúc run còn chạy. Tải lại trang dựng lại đủ từ GET.
 *
 * Tóm tắt suy nghĩ đang sinh (`run.reasoning_delta`) là phần TẠM theo từng bước (`run_id` + `step_no`): hụt seq hay
 * mất kết nối thì bỏ; bước xong thì bản đã lưu trong GET thay thế.
 */
import { useEffect, useRef, useState } from 'react';
import { isPageHidden, useVisibleRevision } from '../lib/pageVisibility';
import { ApiError, getRunActivity, POLL_INTERVAL_MS, type RunActivityView } from './client';
import { keepIfSame } from './sameData';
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
/** Delta suy nghĩ chờ khung hình; khung hình không tới (tab ẩn) thì áp sau khoảng này. */
export const REASONING_FLUSH_FALLBACK_MS = 250;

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

/* Nhiều nơi cùng hiển thị một cây run (khối hoạt động, dòng thời gian, vết của lượt, menu chi tiết, khung luồng) và cùng
   đọc lại theo một event: các lần đọc trùng (cùng run, cùng người, đang chạy) dùng chung một request. Request chung không
   gắn signal của nơi gọi nào (một nơi unmount không làm hỏng nơi khác); nơi đã hủy chỉ bỏ qua kết quả. */
const inflight = new Map<string, Promise<RunActivityView>>();

function readRunActivity(rootRunId: string, devUser: string): Promise<RunActivityView> {
  const key = `${devUser}:${rootRunId}`;
  const pending = inflight.get(key);
  if (pending) return pending;
  const request = getRunActivity(rootRunId, { devUser }).finally(() => { inflight.delete(key); });
  inflight.set(key, request);
  return request;
}

function withAbort<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => reject(new DOMException('Aborted', 'AbortError'));
    if (signal.aborted) { onAbort(); return; }
    signal.addEventListener('abort', onAbort, { once: true });
    promise.then(resolve, reject).finally(() => signal.removeEventListener('abort', onAbort));
  });
}

/** `enabled = false`: không đọc gì (khối hoạt động thu gọn của cây không chạy — Spec 054 chỉ đọc khi cần dòng sống).
 * `settled = true`: cây run đã kết thúc — đọc xong một lần (sau khi kết thúc) thì không đọc lại theo `revision` hay khi
 * SSE nối lại; mỗi event bền của workspace không còn kéo theo một lần đọc cho từng lượt cũ của hội thoại. */
export function useRunActivity(rootRunId: string, devUser: string, active: boolean, enabled = true, settled = false) {
  const { revision: streamRevision, status, subscribeActivity, subscribeReasoningDeltas } = useStreamUpdates();
  // Tab trình duyệt ẩn: không đọc lại theo event; hiện lại thì đọc bù một lần.
  const revision = useVisibleRevision(streamRevision);
  const [view, setView] = useState<RunActivityView | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [drafts, setDrafts] = useState<ReasoningDrafts>({});
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // Khóa `run:user` đã đọc xong khi cây đã kết thúc; còn khớp thì giữ nguyên revision cũ cho effect đọc.
  const loadedSettled = useRef<string | null>(null);
  const settledRef = useRef(settled);
  settledRef.current = settled;
  const loadKey = `${rootRunId}:${devUser}`;
  const frozen = settled && loadedSettled.current === loadKey;
  const frozenRef = useRef(frozen);
  frozenRef.current = frozen;
  const readRevision = useRef(revision);
  if (!frozen) readRevision.current = revision;
  const effectiveRevision = readRevision.current;

  useEffect(() => {
    setView(null); setError(null); setDrafts({});
    loadedSettled.current = null;
  }, [rootRunId, devUser]);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const settledAtStart = settledRef.current;
    withAbort(readRunActivity(rootRunId, devUser), controller.signal)
      .then((next) => {
        if (settledAtStart) loadedSettled.current = `${rootRunId}:${devUser}`;
        setView((current) => keepIfSame(current, next)); setError(null);
      })
      .catch((cause) => {
        if (controller.signal.aborted || (cause instanceof DOMException && cause.name === 'AbortError')) return;
        const failure = cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
        setError(failure);
        // Mất quyền đọc run: bỏ dòng hoạt động đang giữ.
        if (['forbidden', 'not_found', 'unauthenticated'].includes(failure.kind)) setView(null);
      });
    return () => controller.abort();
  }, [rootRunId, devUser, effectiveRevision, refresh, active, enabled, settled]);

  useEffect(() => {
    const schedule = () => {
      if (timer.current !== undefined) return;
      timer.current = setTimeout(() => { timer.current = undefined; setRefresh((value) => value + 1); },
        ACTIVITY_REFRESH_DEBOUNCE_MS);
    };
    const unsubscribe = subscribeActivity((signal) => {
      // Cây đã kết thúc và đã đọc đủ: SSE nối lại không làm dòng hoạt động của nó đổi, không đọc lại.
      if (signal.kind === 'reset' ? !frozenRef.current : signal.rootRunId === rootRunId) schedule();
    });
    return () => { unsubscribe(); clearTimeout(timer.current); timer.current = undefined; };
  }, [subscribeActivity, rootRunId]);

  // Delta suy nghĩ tới dồn dập: gom theo khung hình (như câu trả lời đang stream, useAnswerDrafts) — một lần render cho
  // mọi delta trong khung hình đó thay vì một lần render cho từng delta.
  useEffect(() => {
    let queued: ReasoningDelta[] = [];
    let frame = 0;
    let fallback = 0;
    const flush = () => {
      if (frame) { cancelAnimationFrame(frame); frame = 0; }
      window.clearTimeout(fallback); fallback = 0;
      const batch = queued;
      queued = [];
      if (batch.length) setDrafts((current) => batch.reduce(applyReasoningDelta, current));
    };
    const unsubscribe = subscribeReasoningDeltas((event) => {
      if (event.kind === 'reset') { queued = []; setDrafts({}); return; }
      if (event.delta.root_run_id !== rootRunId) return;
      queued.push(event.delta);
      if (frame || fallback) return;
      if (typeof requestAnimationFrame === 'function') frame = requestAnimationFrame(flush);
      // Tab ẩn không có khung hình: vẫn áp sau một lúc.
      fallback = window.setTimeout(flush, REASONING_FLUSH_FALLBACK_MS);
    });
    return () => {
      unsubscribe();
      if (frame) cancelAnimationFrame(frame);
      window.clearTimeout(fallback);
    };
  }, [subscribeReasoningDeltas, rootRunId]);

  // Không có SSE sống: đọc lại theo nhịp polling trong lúc run còn chạy.
  useEffect(() => {
    if (!enabled || !active || status === 'live') return;
    const interval = setInterval(() => { if (!isPageHidden()) setRefresh((value) => value + 1); }, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [active, status, enabled]);

  return { view, error, drafts };
}
