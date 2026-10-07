/**
 * Câu trả lời đang stream của run gốc (Spec 021). Phần này là TẠM: tin nhắn hoàn chỉnh (GET history) luôn
 * thay thế nó, và nó bị bỏ khi stream hụt/lỗi, outcome không phải final, run dừng không có câu trả lời,
 * hoặc kết nối SSE mất. Không có SSE (polling fallback) thì không có phần tạm nào.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Message, RunView } from './client';
import { useStreamUpdates, type AnswerDelta, type AnswerDeltaEvent } from './useWorkspaceStream';

/** Phần tạm đã kết thúc nhưng tin nhắn thật chưa tới sau khoảng này thì bỏ, không treo mãi. */
export const DRAFT_DONE_TTL_MS = 20_000;

export interface AnswerDraft {
  runId: string;
  streamId: string;
  nextSeq: number;
  text: string;
  done: boolean;
  /** Hụt seq hoặc vào giữa stream: không hiển thị, chờ tin nhắn hoàn chỉnh. */
  broken: boolean;
  /** Tin nhắn của run đã có lúc bắt đầu stream: tin nhắn mới ngoài tập này là bản thật thay thế. */
  baseMessageIds: string[];
  baseRunVersion: number | null;
  doneAt: number | null;
}
export type AnswerDrafts = Record<string, AnswerDraft>;

const TERMINAL = new Set(['succeeded', 'failed', 'cancelled']);

/** Khung hình kế tiếp; không có `requestAnimationFrame` (môi trường không vẽ) thì sau ~16ms. */
function nextFrame(callback: () => void): number {
  return typeof requestAnimationFrame === 'function'
    ? requestAnimationFrame(() => callback())
    : window.setTimeout(callback, 16);
}

function cancelNextFrame(id: number): void {
  if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(id);
  else window.clearTimeout(id);
}

/** Áp một delta; `snapshot` là history/run đang hiển thị lúc stream bắt đầu. */
export function applyAnswerDelta(
  drafts: AnswerDrafts,
  delta: AnswerDelta,
  snapshot: { history: Message[]; runs: Record<string, RunView> },
  now: number,
): AnswerDrafts {
  let draft = drafts[delta.run_id];
  if (!draft || draft.streamId !== delta.stream_id) {
    // Stream mới của run (lượt sửa/lượt model mới) thay stream cũ.
    draft = {
      runId: delta.run_id, streamId: delta.stream_id, nextSeq: 0, text: '', done: false, broken: delta.seq !== 0,
      baseMessageIds: snapshot.history.filter(message => message.run_id === delta.run_id).map(message => message.message_id),
      baseRunVersion: snapshot.runs[delta.run_id]?.version ?? null, doneAt: null,
    };
  } else {
    draft = { ...draft };
  }
  if (!draft.broken) {
    if (delta.seq === draft.nextSeq) {
      draft.text += delta.delta;
      draft.nextSeq += 1;
    } else {
      draft.broken = true;
    }
  }
  if (delta.done) {
    if (delta.final !== true) {
      // Outcome không phải final hợp lệ: bỏ phần tạm.
      const { [delta.run_id]: _dropped, ...rest } = drafts;
      return rest;
    }
    draft.done = true;
    draft.doneAt = now;
  }
  return { ...drafts, [delta.run_id]: draft };
}

/** Phần tạm còn hiển thị: chưa có tin nhắn thật của run, run chưa dừng, chưa quá hạn sau khi kết thúc. */
export function visibleAnswerDrafts(
  drafts: AnswerDrafts,
  history: Message[],
  runs: Record<string, RunView>,
  viewerId: string,
  now: number,
): AnswerDraft[] {
  return Object.values(drafts).filter(draft => {
    if (draft.broken || !draft.text) return false;
    if (draft.doneAt !== null && now - draft.doneAt > DRAFT_DONE_TTL_MS) return false;
    // Spec 054: câu tiến độ của run không thay phần tạm (chỉ tin trả lời/hỏi/duyệt mới thay). Spec 055: tin giao việc
    // của run gốc (có `thread_id`) cũng không.
    const replaced = history.some(message => message.run_id === draft.runId && message.author_ref !== viewerId
      && message.kind !== 'progress' && !message.thread_id && !draft.baseMessageIds.includes(message.message_id));
    if (replaced) return false;
    const run = runs[draft.runId];
    if (run && run.status !== 'running') {
      // Snapshot run có trước stream có thể cũ: khi chưa biết version gốc chỉ tin trạng thái kết thúc.
      if (draft.baseRunVersion === null ? TERMINAL.has(run.status) : run.version > draft.baseRunVersion) return false;
    }
    return true;
  });
}

export function useAnswerDrafts(
  conversationId: string | null,
  history: Message[],
  runs: Record<string, RunView>,
  viewerId: string,
): AnswerDraft[] {
  const { subscribeAnswerDeltas } = useStreamUpdates();
  const [drafts, setDrafts] = useState<AnswerDrafts>({});
  const [now, setNow] = useState(() => Date.now());
  const snapshot = useRef({ history, runs });
  snapshot.current = { history, runs };

  /* Delta tới dồn dập (mỗi vài token một sự kiện SSE); mỗi lần cập nhật state là cả luồng chat render lại. Gom các delta
     tới trong cùng một khung hình rồi áp một lần (lag khi agent đang viết, 07/10). */
  const pending = useRef<AnswerDelta[]>([]);
  const frame = useRef<number | null>(null);
  const scheduled = useRef(false);
  const flush = useCallback(() => {
    scheduled.current = false;
    frame.current = null;
    const batch = pending.current;
    pending.current = [];
    if (!batch.length) return;
    const at = Date.now();
    setNow(at);
    setDrafts(current => batch.reduce((drafts, delta) => applyAnswerDelta(drafts, delta, snapshot.current, at), current));
  }, []);
  const cancelFrame = useCallback(() => {
    if (frame.current !== null) cancelNextFrame(frame.current);
    frame.current = null;
    scheduled.current = false;
    pending.current = [];
  }, []);

  const onEvent = useCallback((event: AnswerDeltaEvent) => {
    if (event.kind === 'reset') { cancelFrame(); setDrafts({}); return; }
    if (!conversationId || event.delta.conversation_id !== conversationId) return;
    pending.current.push(event.delta);
    if (scheduled.current) return;
    scheduled.current = true;
    const id = nextFrame(flush);
    // Khung hình có thể chạy ngay (đồng bộ) — khi đó không còn gì để hủy.
    if (scheduled.current) frame.current = id;
  }, [conversationId, flush, cancelFrame]);

  useEffect(() => {
    setDrafts({});
    const unsubscribe = subscribeAnswerDeltas(onEvent);
    return () => { unsubscribe(); cancelFrame(); };
  }, [subscribeAnswerDeltas, onEvent, cancelFrame]);

  // Phần tạm đã kết thúc tự hết hạn: hẹn một lần render lại đúng lúc quá hạn.
  const pendingExpiry = Object.values(drafts).map(draft => draft.doneAt).filter((at): at is number => at !== null);
  const nextExpiry = pendingExpiry.length ? Math.min(...pendingExpiry) + DRAFT_DONE_TTL_MS + 1 : null;
  useEffect(() => {
    if (nextExpiry === null) return;
    const timer = setTimeout(() => setNow(Date.now()), Math.max(0, nextExpiry - Date.now()));
    return () => clearTimeout(timer);
  }, [nextExpiry]);

  return visibleAnswerDrafts(drafts, history, runs, viewerId, now);
}
