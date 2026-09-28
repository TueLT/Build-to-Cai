/**
 * Một stream theo identity; event bền chỉ invalidates GET, không phải dữ liệu để render.
 * Ngoại lệ (Spec 021): frame tạm `message.delta` (không có id, không replay) mang chữ câu trả lời đang
 * sinh; hook chuyển cho listener (`subscribeAnswerDeltas`), tin nhắn hoàn chỉnh vẫn đọc lại bằng GET.
 */
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { API_V1_PREFIX, DEV_USER_HEADER } from './client';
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

export interface WorkspaceStream {
  revision: number;
  status: StreamStatus;
  retry: () => void;
  subscribeAnswerDeltas: (listener: AnswerDeltaListener) => () => void;
}
export const WorkspaceStreamContext = createContext<WorkspaceStream>({
  revision: 0, status: 'fallback', retry: () => {}, subscribeAnswerDeltas: () => () => {},
});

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
  const subscribeAnswerDeltas = useCallback((listener: AnswerDeltaListener) => {
    deltaListeners.current.add(listener);
    return () => { deltaListeners.current.delete(listener); };
  }, []);
  useEffect(() => {
    const publish = (event: AnswerDeltaEvent) => {
      for (const listener of [...deltaListeners.current]) {
        try { listener(event); } catch { /* listener lỗi không được làm hỏng stream */ }
      }
    };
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
          Accept: 'text/event-stream', [DEV_USER_HEADER]: devUser, ...(cursor ? { 'Last-Event-ID': cursor } : {}),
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
          } else if (frame.event === 'reset_required') {
            cursor = undefined; seen.clear(); invalidate();
          } else if (frame.id) {
            cursor = frame.id;
            if (seen.has(frame.id)) return;
            seen.add(frame.id);
            if (seen.size > 1000) seen.delete(seen.values().next().value!);
            invalidate();
          }
        }, controller.signal);
      } catch { /* Sau lỗi transport, reconnect cùng cursor; quá hạn mới fallback. */ }
      finally { clearTimeout(watchdog); controller.abort(); publish({ kind: 'reset' }); }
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
  return { revision, status, retry, subscribeAnswerDeltas };
}
