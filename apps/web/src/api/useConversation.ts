/** Chat dùng history bền; khi đổi conversation, bỏ mọi response của lựa chọn cũ. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { visibleTimeout } from '../lib/pageVisibility';
import {
  asApiError,
  ApiError, cancelRequest, cancelWaitingRequest, createConversation, pauseRequest, postMessage, postRunGuidance, postRunReply,
  listAgentThreads, listMessages, listRequests, loadRunTree, resumeRequest, stopRun as stopRunRequest,
  uploadConversationFile, POLL_INTERVAL_MS, POLL_MAX_ATTEMPTS,
  type AgentThreadSummary, type ChoiceAnswerCommand, type ConversationFileView, type ConversationView, type DebateJudgmentCommand,
  type Message, type RequestView,
  type RunView,
} from './client';
import { TERMINAL_REQUEST_STATUSES, TERMINAL_RUN_STATUSES } from '../components/workspace/apiLabels';
import { reuseItems, reuseRecord } from './sameData';
import type { SentMessage } from '../components/workspace/ConversationView';
import { rememberTargetAgent } from './useDirectory';
import { dateOptions } from '../lib/locale';

/** Đuôi file được nhận (Spec 026; PDF/DOCX: Spec 169); backend vẫn kiểm cả nội dung thật. */
export const ALLOWED_UPLOAD_EXTENSIONS = ['csv', 'xlsx', 'txt', 'md', 'json', 'png', 'jpg', 'jpeg', 'pdf', 'docx'] as const;
/** `accept` của input chọn file. */
export const UPLOAD_ACCEPT = ALLOWED_UPLOAD_EXTENSIONS.map(extension => `.${extension}`).join(',');

/** File đang soạn kèm tin nhắn (chip): đang tải lên, sẵn sàng (có `fileId`) hoặc lỗi. */
export interface ComposerAttachment {
  localId: string;
  name: string;
  size: number;
  status: 'uploading' | 'ready' | 'error';
  /** Tiến độ tải lên 0–1. */
  progress: number;
  fileId?: string;
  error?: ApiError;
  /** PDF/DOCX (Spec 169): chữ agent đọc được (số trang, số ký tự, có bị cắt). */
  textMeta?: ConversationFileView['text_meta'];
}

function extensionOf(name: string): string {
  return name.includes('.') ? name.split('.').pop()!.toLowerCase() : '';
}

export function uploadExtensionAllowed(name: string): boolean {
  return (ALLOWED_UPLOAD_EXTENSIONS as readonly string[]).includes(extensionOf(name));
}

/** PDF/DOCX: sau khi gửi xong byte, máy chủ còn rút chữ (Spec 169) trước khi trả kết quả. */
export function isDocumentUpload(name: string): boolean {
  return ['pdf', 'docx'].includes(extensionOf(name));
}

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
  // Spec 037: trao đổi giữa agent của hội thoại (thẻ giao việc trong khối hoạt động).
  const [threads, setThreads] = useState<AgentThreadSummary[]>([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [polling, setPolling] = useState(false);
  const [pollExhausted, setPollExhausted] = useState(false);
  const [pollAttempt, setPollAttempt] = useState(0);
  const [pollEpoch, setPollEpoch] = useState(0);
  const pollGeneration = useRef(0);
  const [pendingWait, setPendingWait] = useState<{ runId: string; waitId: string | null; revision: number | null } | null>(null);
  // Spec 026: file đang soạn kèm tin nhắn; giữ ở hook (không ở view) để không mất khi hội thoại mới vừa được tạo.
  const [attachments, setAttachments] = useState<ComposerAttachment[]>([]);
  const conversationRef = useRef<ConversationView | null>(null);
  conversationRef.current = conversation;
  const creatingConversation = useRef<Promise<ConversationView> | null>(null);
  const generation = useRef(0);
  const busy = useRef(false);
  const changed = useRef(onChanged);
  changed.current = onChanged;
  // Dữ liệu đang hiển thị (bản render gần nhất): lần poll so với nó để giữ reference khi không đổi.
  const latest = useRef({ requests, threads, runs, history });
  latest.current = { requests, threads, runs, history };
  // Run đã kết thúc của hội thoại đang mở (đã đọc qua route có kiểm quyền): không GET lại ở các lần poll sau.
  const settledRuns = useRef(new Map<string, RunView>());
  // Hội thoại có sẵn vừa mở: lần đọc đầu chỉ là tải nội dung (danh sách task/thông báo/hội thoại vừa đọc lúc vào app), nên
  // không đọc lại các danh sách đó (mở thẳng một hội thoại bớt 5 request tranh nhau với dòng hoạt động; Spec 140 D16).
  const freshOpen = useRef(false);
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
    freshOpen.current = Boolean(next);
    setTargetAgentId(next?.target_agent_id ?? '');
    setPendingWait(null);
    setAttachments([]);
    setHistory([]); setOutbox([]); setRequests([]); setRuns({}); setThreads([]); setError(null);
    settledRuns.current = new Map();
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
    let cancelTimer = () => {};
    const valid = () => active && current === generation.current && currentPoll === pollGeneration.current;
    async function poll() {
      try {
        const options = { devUser, signal: controller.signal };
        // Đọc request/run trước rồi mới history: trạng thái terminal đã commit cùng câu trả lời.
        const page = await listRequests(conversation!.conversation_id, options);
        // Run đã kết thúc đọc ở lần trước không GET lại (hội thoại dài: hàng chục GET mỗi event SSE).
        const views = await loadRunTree(page.items.flatMap(request => request.run_id ? [request.run_id] : []), options,
          settledRuns.current);
        // History đọc sau run (lý do ở trên); trao đổi giữa agent không phụ thuộc thứ tự nên đọc song song với history.
        const [messages, threadPage] = await Promise.all([
          listMessages(conversation!.conversation_id, options),
          // Trao đổi giữa agent chỉ để hiển thị thẻ giao việc: đọc lỗi thì giữ danh sách cũ, không làm hỏng hội thoại.
          listAgentThreads(conversation!.conversation_id, options).catch((cause: unknown) => {
            if (controller.signal.aborted) throw cause;
            return null;
          }),
        ]);
        if (!valid()) return;
        const firstRead = freshOpen.current;
        freshOpen.current = false;
        for (const run of views) if (TERMINAL_RUN_STATUSES.includes(run.status)) settledRuns.current.set(run.run_id, run);
        // Dữ liệu đọc lại giống dữ liệu đang giữ thì giữ nguyên reference: view hội thoại không dựng lại timeline.
        const snapshot = latest.current;
        const nextRequests = reuseItems(snapshot.requests, page.items, request => request.request_id);
        const nextThreads = threadPage ? reuseItems(snapshot.threads, threadPage.items, thread => thread.thread_id)
          : snapshot.threads;
        const nextRuns = reuseRecord(snapshot.runs, Object.fromEntries(views.map(run => [run.run_id, run])));
        const nextHistory = reuseItems(snapshot.history, messages.items, message => message.message_id);
        const dataChanged = nextRequests !== snapshot.requests || nextThreads !== snapshot.threads
          || nextRuns !== snapshot.runs || nextHistory !== snapshot.history;
        latest.current = { requests: nextRequests, threads: nextThreads, runs: nextRuns, history: nextHistory };
        setRequests(nextRequests);
        setThreads(nextThreads);
        setRuns(nextRuns);
        setHistory(nextHistory);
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
        // Hội thoại không đổi gì so với lần đọc trước (event SSE của nơi khác): danh sách task/thông báo/hội thoại đã tự
        // đọc lại theo `revision`, không gọi thêm một lượt nữa.
        if (settled) { setPolling(false); if (dataChanged && !firstRead) changed.current(); return; }
      } catch (cause) {
        if (!valid() || controller.signal.aborted) return;
        const failure = asApiError(cause);
        setError(failure);
        // Chỉ khi quyền bị thu hồi (401/403/404) mới bỏ nội dung đang giữ; lỗi mạng/5xx tạm thời giữ
        // nguyên history/request/run đã đọc, người dùng thử lại từ banner hoặc SSE kích hoạt lần đọc sau.
        // Lỗi bất kỳ: bỏ bộ nhớ run đã kết thúc, lần đọc sau GET lại cả cây qua route có kiểm quyền.
        settledRuns.current = new Map();
        if (revokesAccess(failure)) { setHistory([]); setRequests([]); setRuns({}); setThreads([]); }
        setPolling(false);
        return;
      }
      if (!valid()) return;
      if (!updates.fallback) return; // SSE sẽ kích hoạt snapshot kế tiếp.
      if (pollAttempt + 1 >= POLL_MAX_ATTEMPTS) { setPolling(false); setPollExhausted(true); return; }
      // Tab trình duyệt ẩn: lượt poll kế tiếp đợi tới khi hiện lại.
      cancelTimer = visibleTimeout(() => setPollAttempt(value => value + 1), POLL_INTERVAL_MS);
    }
    void poll();
    return () => { active = false; controller.abort(); cancelTimer(); };
  }, [conversation, devUser, polling, pollAttempt, pendingWait, pollEpoch, updates.fallback]);

  /** Hội thoại đang mở; chưa có thì tạo (tải file lên trước tin nhắn đầu tiên cần có hội thoại). */
  const ensureConversation = useCallback(async (): Promise<ConversationView> => {
    if (conversationRef.current) return conversationRef.current;
    if (!creatingConversation.current) {
      if (!targetAgentId) {
        throw new ApiError(422, { code: 'no_target_agent', message: 'Chưa có agent đích để gửi yêu cầu.' });
      }
      creatingConversation.current = createConversation(targetAgentId, { devUser }).then(created => {
        conversationRef.current = created;
        setConversation(created);
        setTargetAgentId(created.target_agent_id);
        changed.current();
        return created;
      }).finally(() => { creatingConversation.current = null; });
    }
    return creatingConversation.current;
  }, [targetAgentId, devUser]);

  const patchAttachment = useCallback((localId: string, patch: Partial<ComposerAttachment>) => {
    setAttachments(items => items.map(item => item.localId === localId ? { ...item, ...patch } : item));
  }, []);

  /** Tải file lên hội thoại (Spec 026), mỗi file một chip có tiến độ; đuôi không nhận thì báo lỗi ngay. */
  const attachFiles = useCallback((files: File[]) => {
    const current = generation.current;
    for (const file of files) {
      const localId = crypto.randomUUID();
      if (!uploadExtensionAllowed(file.name)) {
        setAttachments(items => [...items, {
          localId, name: file.name, size: file.size, status: 'error', progress: 0,
          error: new ApiError(415, { code: 'file_type_not_allowed', message: file.name }),
        }]);
        continue;
      }
      setAttachments(items => [...items, { localId, name: file.name, size: file.size, status: 'uploading', progress: 0 }]);
      void (async () => {
        try {
          const target = await ensureConversation();
          const uploaded = await uploadConversationFile(target.conversation_id, file, {
            devUser, onProgress: progress => patchAttachment(localId, { progress }),
          });
          if (current !== generation.current) return;
          patchAttachment(localId, {
            status: 'ready', progress: 1, fileId: uploaded.file_id, name: uploaded.name, textMeta: uploaded.text_meta,
          });
        } catch (cause) {
          if (current !== generation.current) return;
          const failure = asApiError(cause);
          patchAttachment(localId, { status: 'error', error: failure });
        }
      })();
    }
  }, [devUser, ensureConversation, patchAttachment]);

  /** Đính kèm lại file đã có của hội thoại (panel file). */
  const attachExisting = useCallback((file: ConversationFileView) => {
    setAttachments(items => items.some(item => item.fileId === file.file_id) ? items : [...items, {
      localId: crypto.randomUUID(), name: file.name, size: file.size_bytes, status: 'ready', progress: 1,
      fileId: file.file_id, textMeta: file.text_meta,
    }]);
  }, []);

  const removeAttachment = useCallback((localId: string) => {
    setAttachments(items => items.filter(item => item.localId !== localId));
  }, []);

  const readyRefs = attachments.filter(item => item.status === 'ready' && item.fileId).map(item => item.fileId!);
  const uploading = attachments.some(item => item.status === 'uploading');

  /** `targetAgentId`: agent đích chọn ở nơi gửi (composer Workspace); mặc định là agent đích hiện hành. `mentions`
   * (Spec 055 §4): ref được @ (`agent:<id>`); đúng một agent → backend giao thẳng agent đó. `followUpAssignmentId`
   * (wireframe phòng 04/10): nhắn tiếp trong luồng của việc đã xong — việc mới giao `targetAgentId`, tiếp nối assignment. */
  const sendMessage = useCallback(async (text: string, options?: {
    newConversation?: boolean; targetAgentId?: string; mentions?: string[]; followUpAssignmentId?: string;
  }) => {
    if (busy.current || uploading) return;
    const agentId = options?.targetAgentId || targetAgentId;
    const creating = options?.newConversation || conversationRef.current === null;
    // File đính kèm thuộc hội thoại đang mở; "giao việc mới" (hội thoại khác) không mang theo.
    const attachmentRefs = options?.newConversation ? [] : readyRefs;
    if (!(creating ? agentId : conversation?.target_agent_id)) {
      setError(new ApiError(422, { code: 'no_target_agent', message: 'Chưa có agent đích để gửi yêu cầu.' }));
      return;
    }
    busy.current = true;
    const current = generation.current;
    const valid = () => current === generation.current;
    const localId = crypto.randomUUID();
    // Mục A: trong phòng chỉ tin @ agent mới thành việc; không @ agent → tin của người với người (không chấm "đang viết").
    const inRoom = !creating && conversationRef.current?.kind === 'room';
    const followUpSend = !creating && !!options?.followUpAssignmentId && !!options.targetAgentId;
    const expectPosted = inRoom && !followUpSend && !(options?.mentions ?? []).some(ref => ref.startsWith('agent:'));
    setSending(true); setError(null);
    setOutbox(items => [...items, { localId, text, sentAt: new Date().toLocaleTimeString(undefined, dateOptions()),
      ...(expectPosted ? { posted: true } : {}),
      ...(options?.followUpAssignmentId ? { followUpAssignmentId: options.followUpAssignmentId } : {}) }]);
    try {
      // "Giao việc mới" luôn mở chat riêng: tạo conversation mới thay vì gửi vào hội thoại đang mở.
      const target = creating || conversationRef.current === null
        ? await createConversation(agentId, { devUser })
        : conversationRef.current;
      if (!valid()) return;
      if (target.conversation_id !== conversation?.conversation_id) {
        // Hội thoại khác đang mở: dọn state cũ để view không trộn history/request.
        setHistory([]); setRequests([]); setRuns({}); setThreads([]); setPendingWait(null);
        settledRuns.current = new Map();
      }
      setConversation(target);
      setTargetAgentId(target.target_agent_id);
      const followUp = followUpSend
        ? { target_agent_id: options!.targetAgentId!, follow_up_assignment_id: options!.followUpAssignmentId! } : null;
      const receipt = await postMessage(target.conversation_id, {
        text, ...(inRoom ? {} : { target_agent_id: target.target_agent_id }),
        ...(attachmentRefs.length ? { attachment_refs: attachmentRefs } : {}),
        ...(options?.mentions?.length ? { mentions: options.mentions } : {}),
        ...(followUp ?? {}),
      }, { devUser });
      if (!valid()) return;
      if (!inRoom) rememberTargetAgent(devUser, target.target_agent_id);
      if (attachmentRefs.length) setAttachments(items => items.filter(item => !item.fileId || !attachmentRefs.includes(item.fileId)));
      // "posted": tin đã lưu, không có việc nào; nhắc nhiều agent → nhiều request.
      const requestIds = receipt.request_ids?.length ? receipt.request_ids
        : receipt.request_id ? [receipt.request_id] : [];
      setOutbox(items => items.map(item => item.localId === localId ? {
        ...item, requestId: receipt.request_id ?? requestIds[0], requestIds, messageId: receipt.message_id,
        posted: receipt.status === 'posted',
      } : item));
      changed.current(); startPolling();
    } catch (cause) {
      if (!valid()) return;
      const error = asApiError(cause);
      setError(error);
      setOutbox(items => items.map(item => item.localId === localId ? { ...item, error } : item));
    } finally {
      if (valid()) { busy.current = false; setSending(false); }
    }
  }, [conversation, targetAgentId, devUser, startPolling, uploading, readyRefs.join(',')]);

  /** `reply`: chữ, hoặc câu trả lời của thẻ trắc nghiệm (Spec 086: gửi `choice_answers` thay `text`, không kèm file đang
   * soạn). `judgment` (Spec 019): phân xử có cấu trúc cho wait phân xử tranh luận; reply thường không gửi. Trả lỗi của lần
   * gửi (null = đã gửi hoặc không gửi); lỗi của thẻ trắc nghiệm do thẻ tự hiện, không lên banner chung. */
  const replyToRun = useCallback(async (run: RunView, reply: string | ChoiceAnswerCommand[],
    judgment?: DebateJudgmentCommand): Promise<ApiError | null> => {
    const choiceAnswers = typeof reply === 'string' ? null : reply;
    if (busy.current || (uploading && !choiceAnswers) || !run.wait_id || !run.wait_revision) return null;
    const attachmentRefs = judgment || choiceAnswers ? [] : readyRefs;
    busy.current = true;
    const current = generation.current;
    setSending(true); setError(null);
    try {
      await postRunReply(run.run_id, {
        wait_id: run.wait_id, wait_revision: run.wait_revision,
        ...(choiceAnswers ? { choice_answers: choiceAnswers } : { text: reply as string }),
        ...(judgment ? { judgment } : {}),
        ...(attachmentRefs.length ? { attachment_refs: attachmentRefs } : {}),
      }, { devUser });
      if (current === generation.current) {
        if (attachmentRefs.length) setAttachments(items => items.filter(item => !item.fileId || !attachmentRefs.includes(item.fileId)));
        setPendingWait({ runId: run.run_id, waitId: run.wait_id, revision: run.wait_revision });
        startPolling();
      }
      return null;
    } catch (cause) {
      const error = asApiError(cause);
      if (current === generation.current && !choiceAnswers) setError(error);
      return error;
    } finally {
      if (current === generation.current) { busy.current = false; setSending(false); }
    }
  }, [devUser, startPolling, uploading, readyRefs.join(',')]);

  /** Hủy request rồi đọc lại hội thoại: `cancelWaiting` (Spec 030 B1) hủy request đang chờ người, tin đang xếp hàng phía
   * sau chạy tiếp; `cancelQueued` (issue #169) hủy request đang xếp hàng, vd chờ thử lại sau lượt lỗi. */
  const cancelVia = useCallback(async (request: RequestView, cancel: typeof cancelRequest) => {
    if (busy.current) return;
    busy.current = true;
    const current = generation.current;
    setSending(true); setError(null);
    try {
      await cancel(request.request_id, request.version, { devUser });
      if (current === generation.current) { setPendingWait(null); changed.current(); startPolling(); }
    } catch (cause) {
      if (current === generation.current) setError(asApiError(cause));
    } finally {
      if (current === generation.current) { busy.current = false; setSending(false); }
    }
  }, [devUser, startPolling]);
  const cancelWaiting = useCallback((request: RequestView) => cancelVia(request, cancelWaitingRequest), [cancelVia]);
  const cancelQueued = useCallback((request: RequestView) => cancelVia(request, cancelRequest), [cancelVia]);

  /** Spec 045: tạm dừng request đang chạy của viewer; theo dõi tới khi cây dừng ở điểm an toàn (`pause_state` = paused). */
  const pause = useCallback(async (request: RequestView) => {
    if (busy.current) return;
    busy.current = true;
    const current = generation.current;
    setError(null);
    try {
      const view = await pauseRequest(request.request_id, request.version, { devUser });
      if (current === generation.current) {
        setRequests(items => items.map(item => item.request_id === view.request_id ? { ...item, ...view } : item));
        startPolling();
      }
    } catch (cause) {
      if (current === generation.current) setError(asApiError(cause));
    } finally {
      if (current === generation.current) busy.current = false;
    }
  }, [devUser, startPolling]);

  /** Spec 045: tiếp tục request đã tạm dừng; `text` = chỉ dẫn mới (thành tin nhắn), không có thì chạy tiếp như cũ. */
  const resume = useCallback(async (request: RequestView, text?: string) => {
    if (busy.current) return;
    busy.current = true;
    const current = generation.current;
    setSending(true); setError(null);
    try {
      const view = await resumeRequest(request.request_id, request.version, text, { devUser });
      if (current === generation.current) {
        setRequests(items => items.map(item => item.request_id === view.request_id ? { ...item, ...view } : item));
        changed.current(); startPolling();
      }
    } catch (cause) {
      if (current === generation.current) setError(asApiError(cause));
    } finally {
      if (current === generation.current) { busy.current = false; setSending(false); }
    }
  }, [devUser, startPolling]);

  /** Spec 055 §4: Điều hướng riêng một run của request đang chạy của viewer; `sourceMessageId` khi "Áp dụng" tin của
   * người khác. Run nhận chỉ dẫn ở lượt model kế tiếp. Spec 049 (`fallbackToMessage`, chữ gõ khi việc đang chạy): việc
   * đã xong hoặc đổi trạng thái trước khi chỉ dẫn tới (409) → gửi chữ thành tin mới, không mất chữ người đã gõ. */
  const steer = useCallback(async (request: RequestView, run: RunView, text: string, sourceMessageId?: string,
    options?: { fallbackToMessage?: boolean }) => {
    const current = generation.current;
    setError(null);
    try {
      await postRunGuidance(run.run_id, {
        text, expected_version: request.version, ...(sourceMessageId ? { source_message_id: sourceMessageId } : {}),
      }, { devUser });
      if (current === generation.current) { changed.current(); startPolling(); }
    } catch (cause) {
      if (current !== generation.current) return;
      const error = asApiError(cause);
      if (options?.fallbackToMessage && error.status === 409) await sendMessage(text);
      else setError(error);
    }
  }, [devUser, startPolling, sendMessage]);

  /** Spec 055 §4: Dừng riêng một run; run con kết thúc ở điểm an toàn kế tiếp, cha làm tiếp. */
  const stopRun = useCallback(async (run: RunView) => {
    const current = generation.current;
    setError(null);
    try {
      const view = await stopRunRequest(run.run_id, { devUser });
      if (current === generation.current) {
        setRuns(items => ({ ...items, [view.run_id]: { ...items[view.run_id], ...view } }));
        changed.current(); startPolling();
      }
    } catch (cause) {
      if (current === generation.current) setError(asApiError(cause));
    }
  }, [devUser, startPolling]);

  const followDecision = useCallback((runId: string, revision: number) => {
    const run = runs[runId];
    setPendingWait({ runId, waitId: run?.wait_id ?? null, revision });
    startPolling();
  }, [runs, startPolling]);

  return { conversation, targetAgentId, setTargetAgentId, history, outbox, requests, runs, threads,
    sending, error, polling, pollExhausted, startPolling, sendMessage, openConversation, replyToRun, pendingWait, followDecision,
    cancelWaiting, cancelQueued, pause, resume, steer, stopRun,
    attachments, attachFiles, attachExisting, removeAttachment, uploading, ensureConversation };
}

/** Parent chờ children có thể đứng yên ở human wait; toàn children terminal thì vẫn chờ parent resume. */
export function isRunQuiescent(id: string, runs: Record<string, RunView>, visited = new Set<string>()): boolean {
  const run = runs[id];
  if (!run || visited.has(id)) return false;
  // Spec 051: run chờ provider tự chạy tiếp (không chờ người) nên chưa đứng yên: tiếp tục đọc lại.
  if (run.status === 'waiting_human' && run.wait_reason === 'provider_backoff') return false;
  if (TERMINAL_RUN_STATUSES.includes(run.status) || run.status === 'waiting_human') return true;
  if (run.status !== 'waiting_children' || !run.child_refs.length) return false;
  const next = new Set(visited).add(id);
  return run.child_refs.every(child => isRunQuiescent(child, runs, next)) &&
    run.child_refs.some(child => runs[child] && !TERMINAL_RUN_STATUSES.includes(runs[child].status));
}
