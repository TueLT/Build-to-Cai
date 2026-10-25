import { useCallback, useEffect, useRef, useState } from 'react';
import { asApiError, createComputerLiveTicket } from '../../../api/client';
import { closeOutcome, liveSocketUrl, reconnectDelay, type InputMessage, type LiveStatus } from './liveInput';

/** Trạng thái phiên mà live view thấy (tin `{"type":"state"}` của server, mỗi giây và khi đổi). */
export interface LiveSessionState {
  /** `starting` | `ready` | `ending` | `ended` | `failed` của phiên. */
  session: string | null;
  controller: 'agent' | 'user' | null;
  url: string | null;
  title: string | null;
  waitingForUser: boolean;
}

export interface ComputerLive {
  status: LiveStatus;
  /** Lý do của `unreachable`/`blocked`: `too_many_viewers`, `forbidden`, `network`. */
  reason: string | null;
  state: LiveSessionState;
  /** Đã có ít nhất một khung hình trong lần nối này. */
  hasFrame: boolean;
  /** Server từ chối input gần nhất vì người này không đang điều khiển. */
  rejectedInput: boolean;
  /** Gửi input; chỉ đi khi websocket đang mở. */
  send: (message: InputMessage) => boolean;
  /** Nối lại từ đầu (vé mới), đặt lại số lần thử. */
  retry: () => void;
}

const EMPTY_STATE: LiveSessionState = { session: null, controller: null, url: null, title: null, waitingForUser: false };

/**
 * Live view của một phiên (Spec 171 §2): xin vé → mở websocket cùng origin → khung hình JPEG tới `onFrame`, trạng thái
 * vào `state`. Rớt kết nối thì nối lại với vé mới, chờ tăng dần (PC-8: "đang nối lại"); hết lượt thì "không kết nối
 * được" và chờ người bấm Thử lại. Phiên kết thúc (4404) thì dừng hẳn.
 */
export function useComputerLive({ sessionId, devUser, enabled = true, onFrame }: {
  sessionId: string;
  devUser: string;
  enabled?: boolean;
  onFrame: (frame: Blob) => void;
}): ComputerLive {
  const [status, setStatus] = useState<LiveStatus>('connecting');
  const [reason, setReason] = useState<string | null>(null);
  const [state, setState] = useState<LiveSessionState>(EMPTY_STATE);
  const [hasFrame, setHasFrame] = useState(false);
  const [rejectedInput, setRejectedInput] = useState(false);
  const [generation, setGeneration] = useState(0);
  const socketRef = useRef<WebSocket | null>(null);
  const onFrameRef = useRef(onFrame);
  onFrameRef.current = onFrame;

  useEffect(() => {
    if (!enabled) return undefined;
    let disposed = false;
    let attempt = 0;
    let timer = 0;
    const abort = new AbortController();

    const giveUp = (why: string) => {
      setStatus('unreachable');
      setReason(why);
    };
    const schedule = () => {
      const delay = reconnectDelay(attempt);
      if (delay === null) return giveUp('network');
      attempt += 1;
      setStatus('reconnecting');
      setHasFrame(false);
      timer = window.setTimeout(() => void connect(), delay);
      return undefined;
    };

    const connect = async () => {
      let ticket;
      try {
        ticket = await createComputerLiveTicket(sessionId, { devUser, signal: abort.signal });
      } catch (cause) {
        if (disposed) return;
        const error = asApiError(cause);
        if (error.kind === 'not_found' || error.code === 'computer_session_lost') {
          setStatus('ended');
          return;
        }
        if (error.kind === 'forbidden' || error.kind === 'unauthenticated') {
          setStatus('blocked');
          setReason('forbidden');
          return;
        }
        schedule();
        return;
      }
      if (disposed) return;
      const socket = new WebSocket(liveSocketUrl(ticket.path, ticket.ticket, window.location));
      socket.binaryType = 'blob';
      socketRef.current = socket;
      socket.onmessage = (event: MessageEvent) => {
        if (disposed) return;
        if (typeof event.data !== 'string') {
          attempt = 0;
          setStatus('live');
          setHasFrame(true);
          onFrameRef.current(event.data as Blob);
          return;
        }
        let message: Record<string, unknown>;
        try {
          message = JSON.parse(event.data) as Record<string, unknown>;
        } catch {
          return;
        }
        if (message.type === 'state') {
          attempt = 0;
          setStatus((current) => (current === 'ended' ? current : 'live'));
          setReason(null);
          setState((current) => ({
            session: typeof message.status === 'string' ? message.status : current.session,
            controller: message.controller === 'agent' || message.controller === 'user' ? message.controller
              : current.controller,
            url: typeof message.url === 'string' ? message.url : message.url === null ? null : current.url,
            title: typeof message.title === 'string' ? message.title : message.title === null ? null : current.title,
            waitingForUser: typeof message.waiting_for_user === 'boolean' ? message.waiting_for_user
              : current.waitingForUser,
          }));
          if (message.controller === 'user') setRejectedInput(false);
        } else if (message.type === 'error' && message.code === 'not_in_control') {
          setRejectedInput(true);
        }
      };
      socket.onclose = (event: CloseEvent) => {
        if (disposed || socketRef.current !== socket) return;
        socketRef.current = null;
        switch (closeOutcome(event.code)) {
          case 'ended':
            setStatus('ended');
            setState((current) => ({ ...current, controller: null, waitingForUser: false }));
            return;
          case 'blocked':
            setStatus('blocked');
            setReason('forbidden');
            return;
          case 'too_many_viewers':
            giveUp('too_many_viewers');
            return;
          default:
            schedule();
        }
      };
    };

    setStatus('connecting');
    setReason(null);
    setHasFrame(false);
    void connect();
    return () => {
      disposed = true;
      abort.abort();
      window.clearTimeout(timer);
      const socket = socketRef.current;
      socketRef.current = null;
      if (socket && socket.readyState <= WebSocket.OPEN) socket.close(1000);
    };
  }, [sessionId, devUser, enabled, generation]);

  const send = useCallback((message: InputMessage) => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify(message));
    return true;
  }, []);
  const retry = useCallback(() => setGeneration((value) => value + 1), []);

  return { status, reason, state, hasFrame, rejectedInput, send, retry };
}
