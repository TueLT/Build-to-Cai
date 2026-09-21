/** Một stream theo identity; event chỉ invalidates GET, không phải dữ liệu để render. */
import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { API_V1_PREFIX, DEV_USER_HEADER } from './client';
import { runtimeConfig } from './runtimeConfig';

export type StreamStatus = 'connecting' | 'live' | 'reconnecting' | 'fallback' | 'denied';
export interface WorkspaceStream { revision: number; status: StreamStatus; retry: () => void }
export const WorkspaceStreamContext = createContext<WorkspaceStream>({ revision: 0, status: 'fallback', retry: () => {} });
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
  useEffect(() => {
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
      finally { clearTimeout(watchdog); controller.abort(); }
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
  return { revision, status, retry };
}
