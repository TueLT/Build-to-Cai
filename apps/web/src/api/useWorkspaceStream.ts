/**
 * Một stream theo identity; event bền chỉ invalidates GET, không phải dữ liệu để render.
 * Ngoại lệ (Spec 021): frame tạm `message.delta` (không có id, không replay) mang chữ câu trả lời đang
 * sinh; hook chuyển cho listener (`subscribeAnswerDeltas`), tin nhắn hoàn chỉnh vẫn đọc lại bằng GET.
 *
 * Spec 025: event dòng hoạt động (`run.step_*`, `tool.call_*`, `sandbox.exec`, `assignment.dispatched`) có thể tới
 * hàng trăm mỗi run, nên KHÔNG tăng `revision` (tránh đọc lại toàn bộ workspace); chúng chỉ báo cho listener
 * `subscribeActivity` theo run gốc để dòng hoạt động đọc lại `GET /runs/{id}/activity`. Cursor vẫn đi theo `id`.
 * Riêng bước đầu của run gốc tăng `revision` một lần để hội thoại biết run của request (dòng hoạt động mở sớm).
 * Frame tạm `run.reasoning_delta` (tóm tắt suy nghĩ đang sinh) đi qua `subscribeReasoningDeltas`.
 * Spec 060: frame tạm `conversation.typing` (người khác đang nhập trong hội thoại) đi qua `subscribeTyping`.
 * Spec 062 §3: frame tạm `plan.drafting` (run gốc đang soạn kế hoạch, tên các bước đã có) đi qua `subscribePlanDrafting`.
 * Spec 140 §5: event bền `notification.created` vẫn tăng `revision`, và báo thêm id thông báo cho
 * `subscribeNotifications` (thông báo hệ thống của trình duyệt khi người dùng không ở trên tab).
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { API_V1_PREFIX, identityHeaders } from './client';
import { runtimeConfig } from './runtimeConfig';

export type StreamStatus = 'connecting' | 'live' | 'reconnecting' | 'fallback' | 'denied';

/** Frame `message.delta` (contracts/events/message.delta.schema.json). */
export interface AnswerDelta {
  conversation_id: string;
  run_id: string;
  stream_id: string;
  seq: number;
  delta: string;
  done: boolean;
  final: boolean | null;
}
/** `reset`: kết nối SSE mất/đổi; phần tạm đang giữ không còn tin được, chờ tin nhắn hoàn chỉnh. */
export type AnswerDeltaEvent = { kind: 'delta'; delta: AnswerDelta } | { kind: 'reset' };
export type AnswerDeltaListener = (event: AnswerDeltaEvent) => void;

/** Frame `run.reasoning_delta` (contracts/events/run.reasoning_delta.schema.json). */
export interface ReasoningDelta {
  conversation_id: string;
  run_id: string;
  root_run_id: string;
  step_no: number;
  stream_id: string;
  seq: number;
  delta: string;
  done: boolean;
}
export type ReasoningDeltaEvent = { kind: 'delta'; delta: ReasoningDelta } | { kind: 'reset' };
export type ReasoningDeltaListener = (event: ReasoningDeltaEvent) => void;

/** Frame `conversation.typing` (contracts/events/conversation.typing.schema.json, Spec 060). */
export interface TypingFrame { conversation_id: string; user_id: string; typing: boolean }
/** `reset`: kết nối SSE mất/đổi, mọi chỉ báo đang giữ không còn tin được. */
export type TypingEvent = { kind: 'typing'; frame: TypingFrame } | { kind: 'reset' };
export type TypingListener = (event: TypingEvent) => void;

/** Frame `plan.drafting` (contracts/events/plan.drafting.schema.json, Spec 062 §3). */
export interface PlanDraftingFrame { conversation_id: string; run_id: string; steps: string[] }
/** `reset`: kết nối SSE mất/đổi; bản nháp đang giữ không còn tin được, chờ kế hoạch thật. */
export type PlanDraftingEvent = { kind: 'drafting'; frame: PlanDraftingFrame } | { kind: 'reset' };
export type PlanDraftingListener = (event: PlanDraftingEvent) => void;

/** Id thông báo vừa tạo cho viewer (`notification.created`, đã lọc trùng theo id event). */
export type NotificationListener = (notificationId: string) => void;

/** Kiểm hình dạng frame "đang lập kế hoạch"; sai thì bỏ (không đoán). */
export function parsePlanDrafting(data: Record<string, unknown>): PlanDraftingFrame | null {
  if (typeof data.conversation_id !== 'string' || !data.conversation_id) return null;
  if (typeof data.run_id !== 'string' || !data.run_id) return null;
  const steps = data.steps ?? [];
  if (!Array.isArray(steps) || !steps.every((step) => typeof step === 'string')) return null;
  return { conversation_id: data.conversation_id, run_id: data.run_id, steps: steps as string[] };
}

/** Kiểm hình dạng frame đang nhập; sai thì bỏ (không đoán). */
export function parseTyping(data: Record<string, unknown>): TypingFrame | null {
  if (typeof data.conversation_id !== 'string' || !data.conversation_id) return null;
  if (typeof data.user_id !== 'string' || !data.user_id || typeof data.typing !== 'boolean') return null;
  return { conversation_id: data.conversation_id, user_id: data.user_id, typing: data.typing };
}

/** Event bền của dòng hoạt động (Spec 025): không tăng `revision`, chỉ báo listener theo run gốc. */
export const ACTIVITY_EVENT_TYPES = new Set([
  'run.step_started', 'run.step_finished', 'tool.call_started', 'tool.call_finished', 'sandbox.exec', 'assignment.dispatched',
]);
/** `changed`: có bước mới/đổi trong cây `rootRunId`; `reset`: kết nối mất/đổi, đọc lại khi có kết nối. */
export type ActivitySignal = { kind: 'changed'; rootRunId: string } | { kind: 'reset' };
export type ActivityListener = (signal: ActivitySignal) => void;

export interface WorkspaceStream {
  revision: number;
  status: StreamStatus;
  retry: () => void;
  subscribeAnswerDeltas: (listener: AnswerDeltaListener) => () => void;
  subscribeReasoningDeltas: (listener: ReasoningDeltaListener) => () => void;
  subscribeActivity: (listener: ActivityListener) => () => void;
  subscribeTyping: (listener: TypingListener) => () => void;
  subscribePlanDrafting: (listener: PlanDraftingListener) => () => void;
  subscribeNotifications: (listener: NotificationListener) => () => void;
}
export const WorkspaceStreamContext = createContext<WorkspaceStream>({
  revision: 0, status: 'fallback', retry: () => {}, subscribeAnswerDeltas: () => () => {},
  subscribeReasoningDeltas: () => () => {}, subscribeActivity: () => () => {}, subscribeTyping: () => () => {},
  subscribePlanDrafting: () => () => {}, subscribeNotifications: () => () => {},
});

/** Kiểm hình dạng frame tóm tắt suy nghĩ; sai thì bỏ (không đoán). */
export function parseReasoningDelta(data: Record<string, unknown>): ReasoningDelta | null {
  const text = (key: string) => typeof data[key] === 'string' && (data[key] as string).length > 0;
  if (!text('conversation_id') || !text('run_id') || !text('root_run_id') || !text('stream_id')) return null;
  if (!Number.isSafeInteger(data.step_no) || (data.step_no as number) < 1) return null;
  if (!Number.isSafeInteger(data.seq) || (data.seq as number) < 0 || typeof data.delta !== 'string') return null;
  const done = data.done ?? false;
  if (typeof done !== 'boolean') return null;
  return {
    conversation_id: data.conversation_id as string, run_id: data.run_id as string,
    root_run_id: data.root_run_id as string, step_no: data.step_no as number, stream_id: data.stream_id as string,
    seq: data.seq as number, delta: data.delta, done,
  };
}

function activityRoot(data: Record<string, unknown>): string | null {
  const payload = data.payload as Record<string, unknown> | undefined;
  return payload && typeof payload.root_run_id === 'string' && payload.root_run_id ? payload.root_run_id : null;
}

export function isRootFirstStep(event: string, data: Record<string, unknown>): boolean {
  const payload = data.payload as Record<string, unknown> | undefined;
  return event === 'run.step_started' && !!payload && payload.step_no === 1 && payload.run_id === payload.root_run_id;
}

function notify<T>(listeners: Set<(event: T) => void>, event: T) {
  for (const listener of [...listeners]) {
    try { listener(event); } catch { /* listener lỗi không được làm hỏng stream */ }
  }
}

/** Kiểm hình dạng frame delta; sai thì bỏ (không đoán). */
export function parseAnswerDelta(data: Record<string, unknown>): AnswerDelta | null {
  const text = (key: string) => typeof data[key] === 'string' && (data[key] as string).length > 0;
  if (!text('conversation_id') || !text('run_id') || !text('stream_id')) return null;
  if (!Number.isSafeInteger(data.seq) || (data.seq as number) < 0 || typeof data.delta !== 'string') return null;
  const done = data.done ?? false;
  const final = data.final ?? null;
  if (typeof done !== 'boolean' || (final !== null && typeof final !== 'boolean')) return null;
  return {
    conversation_id: data.conversation_id as string, run_id: data.run_id as string, stream_id: data.stream_id as string,
    seq: data.seq as number, delta: data.delta, done, final,
  };
}
export const useStreamUpdates = () => useContext(WorkspaceStreamContext);

export interface StreamFrame { event: string; id?: string; data: string }
/** SSE data nhiều dòng, comments/heartbeat bị bỏ qua; chunk UTF-8 do TextDecoder giữ lại. */
export async function readFrames(body: ReadableStream<Uint8Array>, onFrame: (frame: StreamFrame) => void, signal: AbortSignal) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  const cancel = () => { void reader.cancel().catch(() => {}); };
  signal.addEventListener('abort', cancel, { once: true });
  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      if (buffer.length > 1_000_000) throw new Error('Stream frame quá lớn');
      let boundary: RegExpExecArray | null;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const raw = buffer.slice(0, boundary.index); buffer = buffer.slice(boundary.index + boundary[0].length);
        let event = 'message'; let id: string | undefined; const data: string[] = [];
        for (const line of raw.split(/\r?\n/)) {
          if (line.startsWith(':')) continue;
          const colon = line.indexOf(':');
          const key = colon < 0 ? line : line.slice(0, colon);
          const text = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '');
          if (key === 'event') event = text;
          if (key === 'id' && !text.includes('\0')) id = text;
          if (key === 'data') data.push(text);
        }
        if (data.length && !signal.aborted) onFrame({ event, id, data: data.join('\n') });
      }
    }
  } finally { signal.removeEventListener('abort', cancel); reader.releaseLock(); }
}

export function useWorkspaceStream(devUser: string): WorkspaceStream {
  const [revision, setRevision] = useState(0);
  const [status, setStatus] = useState<StreamStatus>('connecting');
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt(value => value + 1), []);
  const deltaListeners = useRef(new Set<AnswerDeltaListener>());
  const reasoningListeners = useRef(new Set<ReasoningDeltaListener>());
  const activityListeners = useRef(new Set<ActivityListener>());
  const typingListeners = useRef(new Set<TypingListener>());
  const draftingListeners = useRef(new Set<PlanDraftingListener>());
  const notificationListeners = useRef(new Set<NotificationListener>());
  const subscribeAnswerDeltas = useCallback((listener: AnswerDeltaListener) => {
    deltaListeners.current.add(listener);
    return () => { deltaListeners.current.delete(listener); };
  }, []);
  const subscribeReasoningDeltas = useCallback((listener: ReasoningDeltaListener) => {
    reasoningListeners.current.add(listener);
    return () => { reasoningListeners.current.delete(listener); };
  }, []);
  const subscribeActivity = useCallback((listener: ActivityListener) => {
    activityListeners.current.add(listener);
    return () => { activityListeners.current.delete(listener); };
  }, []);
  const subscribeTyping = useCallback((listener: TypingListener) => {
    typingListeners.current.add(listener);
    return () => { typingListeners.current.delete(listener); };
  }, []);
  const subscribePlanDrafting = useCallback((listener: PlanDraftingListener) => {
    draftingListeners.current.add(listener);
    return () => { draftingListeners.current.delete(listener); };
  }, []);
  const subscribeNotifications = useCallback((listener: NotificationListener) => {
    notificationListeners.current.add(listener);
    return () => { notificationListeners.current.delete(listener); };
  }, []);
  useEffect(() => {
    const publish = (event: AnswerDeltaEvent) => notify(deltaListeners.current, event);
    let active = true;
    let cursor: string | undefined;
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let invalidateTimer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController;
    const seen = new Set<string>();
    const invalidate = () => {
      if (invalidateTimer !== undefined) return;
      invalidateTimer = setTimeout(() => { invalidateTimer = undefined; if (active) setRevision(value => value + 1); }, 0);
    };
    async function connect() {
      controller = new AbortController();
      setStatus(failures ? 'reconnecting' : 'connecting');
      const started = Date.now();
      // Timeout cả connection/ready để fetch treo không khóa cập nhật mãi.
      let watchdog = setTimeout(() => controller.abort(), runtimeConfig.streamIdleTimeoutMs);
      const alive = () => { clearTimeout(watchdog); watchdog = setTimeout(() => controller.abort(), runtimeConfig.streamIdleTimeoutMs); };
      try {
        const response = await fetch(`${API_V1_PREFIX}/stream`, { signal: controller.signal, headers: {
          Accept: 'text/event-stream', ...identityHeaders(devUser), ...(cursor ? { 'Last-Event-ID': cursor } : {}),
        } });
        if (!active) return;
        if (response.status === 401 || response.status === 403) { setStatus('denied'); invalidate(); return; }
        if ([404, 501, 503].includes(response.status)) { setStatus('fallback'); invalidate(); return; }
        if (!response.ok || !response.body || !response.headers.get('content-type')?.includes('text/event-stream')) throw new Error('Stream unavailable');
        // Heartbeat comments also refresh idle timeout; wrapper avoids rendering their body.
        const body = response.body.pipeThrough(new TransformStream<Uint8Array, Uint8Array>({ transform(chunk, output) { alive(); output.enqueue(chunk); } }));
        await readFrames(body, frame => {
          if (!active) return;
          const data = JSON.parse(frame.data) as Record<string, unknown>;
          if (frame.event === 'ready') {
            if (typeof data.cursor !== 'string') throw new Error('Missing stream cursor');
            cursor = data.cursor; setStatus('live'); invalidate(); // GET sau ready khép gap với bootstrap.
          } else if (frame.event === 'message.delta') {
            // Frame tạm: không có id, không đụng cursor/invalidate.
            const delta = parseAnswerDelta(data);
            if (delta) publish({ kind: 'delta', delta });
          } else if (frame.event === 'run.reasoning_delta') {
            // Frame tạm (Spec 025): không có id, không đụng cursor/invalidate.
            const delta = parseReasoningDelta(data);
            if (delta) notify(reasoningListeners.current, { kind: 'delta', delta } as ReasoningDeltaEvent);
          } else if (frame.event === 'conversation.typing') {
            // Frame tạm (Spec 060): không có id, không đụng cursor/invalidate.
            const typing = parseTyping(data);
            if (typing) notify(typingListeners.current, { kind: 'typing', frame: typing } as TypingEvent);
          } else if (frame.event === 'plan.drafting') {
            // Frame tạm (Spec 062 §3): không có id, không đụng cursor/invalidate.
            const drafting = parsePlanDrafting(data);
            if (drafting) notify(draftingListeners.current, { kind: 'drafting', frame: drafting } as PlanDraftingEvent);
          } else if (frame.event === 'reset_required') {
            cursor = undefined; seen.clear(); invalidate();
            notify(activityListeners.current, { kind: 'reset' } as ActivitySignal);
          } else if (frame.id) {
            cursor = frame.id;
            if (seen.has(frame.id)) return;
            seen.add(frame.id);
            if (seen.size > 1000) seen.delete(seen.values().next().value!);
            if (ACTIVITY_EVENT_TYPES.has(frame.event)) {
              const rootRunId = activityRoot(data);
              if (rootRunId) notify(activityListeners.current, { kind: 'changed', rootRunId } as ActivitySignal);
              // Bước đầu của run gốc: đọc lại workspace một lần để biết run của request (mở dòng hoạt động sớm).
              if (isRootFirstStep(frame.event, data)) invalidate();
              return;
            }
            if (frame.event === 'notification.created') {
              const id = (data.payload as Record<string, unknown> | undefined)?.notification_id;
              if (typeof id === 'string' && id) notify(notificationListeners.current, id);
            }
            invalidate();
          }
        }, controller.signal);
      } catch { /* Sau lỗi transport, reconnect cùng cursor; quá hạn mới fallback. */ }
      finally {
        clearTimeout(watchdog); controller.abort(); publish({ kind: 'reset' });
        notify(reasoningListeners.current, { kind: 'reset' } as ReasoningDeltaEvent);
        notify(activityListeners.current, { kind: 'reset' } as ActivitySignal);
        notify(typingListeners.current, { kind: 'reset' } as TypingEvent);
        notify(draftingListeners.current, { kind: 'reset' } as PlanDraftingEvent);
      }
      if (!active) return;
      if (Date.now() - started >= runtimeConfig.streamReconnectMaxMs) failures = 0;
      failures += 1;
      if (failures >= runtimeConfig.streamReconnectAttempts) { setStatus('fallback'); invalidate(); return; }
      setStatus('reconnecting');
      timer = setTimeout(() => { if (active) void connect(); }, Math.min(runtimeConfig.streamReconnectBaseMs * 2 ** (failures - 1), runtimeConfig.streamReconnectMaxMs));
    }
    void connect();
    return () => { active = false; controller?.abort(); clearTimeout(timer); clearTimeout(invalidateTimer); };
  }, [devUser, attempt]);
  // Value của WorkspaceStreamContext: chỉ đổi khi revision/status đổi, không theo mỗi lần component cha render.
  return useMemo(() => ({ revision, status, retry, subscribeAnswerDeltas, subscribeReasoningDeltas, subscribeActivity,
    subscribeTyping, subscribePlanDrafting, subscribeNotifications }), [revision, status, retry, subscribeAnswerDeltas,
    subscribeReasoningDeltas, subscribeActivity, subscribeTyping, subscribePlanDrafting, subscribeNotifications]);
}
