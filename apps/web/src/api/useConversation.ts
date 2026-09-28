/** Chat dùng history bền; khi đổi conversation, bỏ mọi response của lựa chọn cũ. */
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError, createConversation, postMessage, postRunReply, listMessages, listRequests, loadRunTree,
  POLL_INTERVAL_MS, POLL_MAX_ATTEMPTS,
  type ConversationView, type DebateJudgmentCommand, type Message, type RequestView, type RunView,
} from './client';
import { TERMINAL_REQUEST_STATUSES, TERMINAL_RUN_STATUSES } from '../components/workspace/apiLabels';
import type { SentMessage } from '../components/workspace/ConversationView';

/** Lỗi cho thấy danh tính hiện tại không còn được xem hội thoại: phải bỏ nội dung đang giữ. */
export function revokesAccess(error: ApiError): boolean {
  return error.kind === 'forbidden' || error.kind === 'not_found' || error.kind === 'unauthenticated';
}

export function useConversation(
  devUser: string,
  onChanged: () => void,
  updates: { revision: number; fallback: boolean } = { revision: 0, fallback: true },
  defaultTargetAgentId = '',
) {
  const [conversation, setConversation] = useState<ConversationView | null>(null);
  // Agent đích do người dùng/hội thoại chọn; rỗng thì theo mặc định hiện hành. Mặc định được tính lại
  // khi danh bạ tải xong (agent và member tải song song), nên không "dính" giá trị tạm lúc member chưa về.
  const [chosenTargetAgentId, setTargetAgentId] = useState('');
  const targetAgentId = chosenTargetAgentId || defaultTargetAgentId;
  const [history, setHistory] = useState<Message[]>([]);
  const [outbox, setOutbox] = useState<SentMessage[]>([]);
  const [requests, setRequests] = useState<RequestView[]>([]);
  const [runs, setRuns] = useState<Record<string, RunView>>({});
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [polling, setPolling] = useState(false);
  const [pollExhausted, setPollExhausted] = useState(false);
  const [pollAttempt, setPollAttempt] = useState(0);
  const [pollEpoch, setPollEpoch] = useState(0);
  const pollGeneration = useRef(0);
  const [pendingWait, setPendingWait] = useState<{ runId: string; waitId: string | null; revision: number | null } | null>(null);
  const generation = useRef(0);
  const busy = useRef(false);
  const changed = useRef(onChanged);
  changed.current = onChanged;
  useEffect(() => () => { generation.current += 1; }, []);

  const startPolling = useCallback(() => {
    // Receipt mới vô hiệu hóa mọi snapshot/timer đang đọc trước mutation.
    pollGeneration.current += 1;
    setPollEpoch(value => value + 1);
    setPollAttempt(0);
    setPollExhausted(false);
    setPolling(true);
  }, []);

  const openConversation = useCallback((next: ConversationView | null) => {
    generation.current += 1;
    pollGeneration.current += 1;
    setPollEpoch(value => value + 1);
    busy.current = false;
    setSending(false);
    setConversation(next);
    setTargetAgentId(next?.target_agent_id ?? '');
    setPendingWait(null);
    setHistory([]); setOutbox([]); setRequests([]); setRuns({}); setError(null);
    setPollAttempt(0); setPollExhausted(false); setPolling(Boolean(next));
  }, []);

  useEffect(() => {
    if (conversation) startPolling();
  }, [updates.revision, updates.fallback, startPolling]);

  useEffect(() => {
    if (!polling || !conversation) return;
    const controller = new AbortController();
    const current = generation.current;
    const currentPoll = pollGeneration.current;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const valid = () => active && current === generation.current && currentPoll === pollGeneration.current;
    async function poll() {
      try {
        const options = { devUser, signal: controller.signal };
        // Đọc request/run trước rồi mới history: trạng thái terminal đã commit cùng câu trả lời.
        const page = await listRequests(conversation!.conversation_id, options);
        const views = await loadRunTree(page.items.flatMap(request => request.run_id ? [request.run_id] : []), options);
        const messages = await listMessages(conversation!.conversation_id, options);
        if (!valid()) return;
        setRequests(page.items);
        setRuns(Object.fromEntries(views.map(run => [run.run_id, run])));
        setHistory(messages.items);
        setError(null);
        const storedIds = new Set(messages.items.map(message => message.message_id));
        setOutbox(items => items.filter(item => !item.messageId || !storedIds.has(item.messageId)));
        const stillPending = pendingWait && views.some(run => run.run_id === pendingWait.runId &&
          run.status === 'waiting_human' && run.wait_id === pendingWait.waitId && run.wait_revision === pendingWait.revision);
        if (pendingWait && !stillPending) setPendingWait(null);
        const byId = Object.fromEntries(views.map(run => [run.run_id, run]));
        const settled = !stillPending && page.items.every(request =>
          TERMINAL_REQUEST_STATUSES.includes(request.status) ||
          (request.run_id && isRunQuiescent(request.run_id, byId))
        );
        if (settled) { setPolling(false); changed.current(); return; }
      } catch (cause) {
        if (!valid() || controller.signal.aborted) return;
        const failure = cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
        setError(failure);
        // Chỉ khi quyền bị thu hồi (401/403/404) mới bỏ nội dung đang giữ; lỗi mạng/5xx tạm thời giữ
        // nguyên history/request/run đã đọc, người dùng thử lại từ banner hoặc SSE kích hoạt lần đọc sau.
        if (revokesAccess(failure)) { setHistory([]); setRequests([]); setRuns({}); }
        setPolling(false);
        return;
      }
      if (!valid()) return;
      if (!updates.fallback) return; // SSE sẽ kích hoạt snapshot kế tiếp.
      if (pollAttempt + 1 >= POLL_MAX_ATTEMPTS) { setPolling(false); setPollExhausted(true); return; }
      timer = setTimeout(() => setPollAttempt(value => value + 1), POLL_INTERVAL_MS);
    }
    void poll();
    return () => { active = false; controller.abort(); clearTimeout(timer); };
  }, [conversation, devUser, polling, pollAttempt, pendingWait, pollEpoch, updates.fallback]);

  /** `targetAgentId`: agent đích chọn ở nơi gửi (composer Workspace); mặc định là agent đích hiện hành. */
  const sendMessage = useCallback(async (text: string, options?: { newConversation?: boolean; targetAgentId?: string }) => {
    if (busy.current) return;
    const agentId = options?.targetAgentId || targetAgentId;
    const creating = options?.newConversation || conversation === null;
    if (!(creating ? agentId : conversation?.target_agent_id)) {
      setError(new ApiError(422, { code: 'no_target_agent', message: 'Chưa có agent đích để gửi yêu cầu.' }));
      return;
    }
    busy.current = true;
    const current = generation.current;
    const valid = () => current === generation.current;
    const localId = crypto.randomUUID();
    setSending(true); setError(null);
    setOutbox(items => [...items, { localId, text, sentAt: new Date().toLocaleTimeString() }]);
    try {
      // "Giao việc mới" luôn mở chat riêng: tạo conversation mới thay vì gửi vào hội thoại đang mở.
      const target = creating || conversation === null
        ? await createConversation(agentId, { devUser })
        : conversation;
      if (!valid()) return;
      if (target.conversation_id !== conversation?.conversation_id) {
        // Hội thoại khác đang mở: dọn state cũ để view không trộn history/request.
        setHistory([]); setRequests([]); setRuns({}); setPendingWait(null);
      }
      setConversation(target);
      setTargetAgentId(target.target_agent_id);
      const receipt = await postMessage(target.conversation_id, { text, target_agent_id: target.target_agent_id }, { devUser });
      if (!valid()) return;
      setOutbox(items => items.map(item => item.localId === localId ?
        { ...item, requestId: receipt.request_id, messageId: receipt.message_id } : item));
      changed.current(); startPolling();
    } catch (cause) {
      if (!valid()) return;
      const error = cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
      setError(error);
      setOutbox(items => items.map(item => item.localId === localId ? { ...item, error } : item));
    } finally {
      if (valid()) { busy.current = false; setSending(false); }
    }
  }, [conversation, targetAgentId, devUser, startPolling]);

  /** `judgment` (Spec 019): phân xử có cấu trúc cho wait phân xử tranh luận; reply thường không gửi. */
  const replyToRun = useCallback(async (run: RunView, text: string, judgment?: DebateJudgmentCommand) => {
    if (busy.current || !run.wait_id || !run.wait_revision) return;
    busy.current = true;
    const current = generation.current;
    setSending(true); setError(null);
    try {
      await postRunReply(run.run_id, {
        wait_id: run.wait_id, wait_revision: run.wait_revision, text, ...(judgment ? { judgment } : {}),
      }, { devUser });
      if (current === generation.current) {
        setPendingWait({ runId: run.run_id, waitId: run.wait_id, revision: run.wait_revision });
        startPolling();
      }
    } catch (cause) {
      if (current === generation.current) setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally {
      if (current === generation.current) { busy.current = false; setSending(false); }
    }
  }, [devUser, startPolling]);

  const followDecision = useCallback((runId: string, revision: number) => {
    const run = runs[runId];
    setPendingWait({ runId, waitId: run?.wait_id ?? null, revision });
    startPolling();
  }, [runs, startPolling]);

  return { conversation, targetAgentId, setTargetAgentId, history, outbox, requests, runs,
    sending, error, polling, pollExhausted, startPolling, sendMessage, openConversation, replyToRun, pendingWait, followDecision };
}

/** Parent chờ children có thể đứng yên ở human wait; toàn children terminal thì vẫn chờ parent resume. */
export function isRunQuiescent(id: string, runs: Record<string, RunView>, visited = new Set<string>()): boolean {
  const run = runs[id];
  if (!run || visited.has(id)) return false;
  if (TERMINAL_RUN_STATUSES.includes(run.status) || run.status === 'waiting_human') return true;
  if (run.status !== 'waiting_children' || !run.child_refs.length) return false;
  const next = new Set(visited).add(id);
  return run.child_refs.every(child => isRunQuiescent(child, runs, next)) &&
    run.child_refs.some(child => runs[child] && !TERMINAL_RUN_STATUSES.includes(runs[child].status));
}
