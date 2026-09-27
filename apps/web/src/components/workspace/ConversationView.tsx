import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Persona } from '../../types/cai-workspace';
import type {
  ApiError,
  DebateJudgmentCommand,
  Message,
  ConversationView as ConversationResource,
  RequestView,
  RunView,
  TaskView,
} from '../../api/client';
import type { AgentOption } from '../../api/useDirectory';
import { useRefDisplay } from './identityDisplay';
import { MessageSources } from './MessageSources';
import { RunSidePanel } from './RunStepsPanel';
import { ActivityBlock, descendantRuns } from './ActivityBlock';
import { DebatePanel } from './DebatePanel';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import { ChatComposer } from '../common/ChatComposer';
import { CaiMascot } from '../common/CaiMascot';
import {
  AlertCircle,
  BarChart3,
  FileText,
  Grid2X2,
  PanelRight,
  PanelRightClose,
  ListTodo,
  Paperclip,
  Send,
  Zap,
} from 'lucide';

export interface SentMessage {
  localId: string;
  text: string;
  sentAt: string;
  requestId?: string;
  messageId?: string;
  error?: ApiError | null;
}

interface ConversationViewProps {
  conversation: ConversationResource | null;
  targetAgentId: string;
  onChangeTargetAgent: (agentId: string) => void;
  history: Message[];
  outbox: SentMessage[];
  requests: RequestView[];
  runs: Record<string, RunView>;
  sending: boolean;
  replyPending: boolean;
  error: ApiError | null;
  polling: boolean;
  pollExhausted: boolean;
  onResumePolling: () => void;
  onSendMessage: (text: string) => void;
  onOpenApproval: (proposalId: string) => void;
  /** `judgment`: phân xử có cấu trúc cho wait phân xử tranh luận (Spec 019). */
  onReply: (run: RunView, text: string, judgment?: DebateJudgmentCommand) => void;
  currentPersona: Persona;
  /** Nguồn skill cho menu "/"; chỉ gọi khi người dùng gõ "/". */
  loadSkills?: LoadSkills;
  /** Agent đích chọn được khi mở hội thoại mới (GET /agents). */
  agentOptions?: AgentOption[];
  /** Task viewer được xem: hiện việc giao cho người trong khối hoạt động. */
  tasks?: TaskView[];
  onOpenTask?: (task: TaskView) => void;
}

/** Lỗi/backoff của request: câu hiển thị theo failure_code, next_attempt_at. */
function RequestNotices({ requests }: { requests: RequestView[] }) {
  const { t } = useTranslation();
  const notices = requests.flatMap((request): { id: string; text: string; tone: 'red' | 'amber' }[] => {
    if (request.status === 'failed') {
      const code = request.failure_code ?? 'unknown';
      const text = code === 'attempts_exhausted' || code === 'approval_expired'
        ? t(`conversation.requestFailed.${code}`)
        : t('conversation.requestFailed.other', { code });
      return [{ id: request.request_id, text, tone: 'red' }];
    }
    if (request.next_attempt_at && !['finished', 'cancelled'].includes(request.status)) {
      const time = new Date(request.next_attempt_at);
      const label = Number.isNaN(time.getTime()) ? request.next_attempt_at : time.toLocaleTimeString();
      return [{ id: request.request_id, text: t('conversation.retryAt', { time: label }), tone: 'amber' }];
    }
    return [];
  });
  if (!notices.length) return null;
  return (
    <div className="space-y-2">
      {notices.map((notice) => (
        <div
          key={notice.id}
          role={notice.tone === 'red' ? 'alert' : 'status'}
          className={`flex items-start gap-2 rounded-lg border p-3 text-xs ${
            notice.tone === 'red'
              ? 'border-[var(--red)]/30 text-[var(--red)]'
              : 'border-[var(--amber)]/30 bg-[var(--amber-soft)] text-[var(--foreground)]'
          }`}
        >
          <MorphIcon icon={AlertCircle} size={14} className="mt-0.5 flex-none" />
          <span>{notice.text}</span>
        </div>
      ))}
    </div>
  );
}

const starterCards = [
  {
    title: 'Đặt câu hỏi',
    description: 'Nhận thông tin, giải thích và phân tích chuyên sâu',
    icon: FileText,
    prompt: 'Giải thích tình hình hiện tại và đề xuất các bước tiếp theo.',
  },
  {
    title: 'Lập kế hoạch',
    description: 'Phân rã nhiệm vụ và tạo kế hoạch hành động',
    icon: ListTodo,
    prompt: 'Lập kế hoạch hành động cho nhiệm vụ này với các bước rõ ràng.',
  },
  {
    title: 'Phân tích dữ liệu',
    description: 'Yêu cầu phân tích, tạo báo cáo và trực quan hóa',
    icon: BarChart3,
    prompt: 'Phân tích dữ liệu gần đây và tạo báo cáo tóm tắt các điểm quan trọng.',
  },
  {
    title: 'Sử dụng công cụ',
    description: 'Kết nối các công cụ để thực hiện tác vụ phức tạp',
    icon: Zap,
    prompt: 'Sử dụng các công cụ phù hợp để xử lý yêu cầu này.',
  },
] as const;

function nextTypingChunkSize(text: string, cursor: number): number {
  const char = text[cursor] ?? '';
  const next = text[cursor + 1] ?? '';
  if (!char) return 1;
  if (char === '\n' || /[.!?]/.test(char)) return 1;
  if (/[,;:)]/.test(char)) return 2;
  if (char === ' ') return Math.min(2, text.length - cursor);
  const nextBreak = text.slice(cursor).search(/[\s.,!?;:\n]/);
  const wordRemaining = nextBreak === -1 ? text.length - cursor : nextBreak;
  if (wordRemaining <= 2) return wordRemaining;
  if (next && next !== ' ' && cursor % 4 !== 0) return Math.min(3, wordRemaining);
  return Math.min(2, wordRemaining);
}

function nextTypingDelay(char: string, previousChar: string, cursor: number): number {
  if (/[.!?]/.test(previousChar)) return 260;
  if (/[,;:]/.test(previousChar)) return 150;
  if (previousChar === '\n') return 190;
  if (char === ' ') return 36;
  return 42 + ((cursor % 4) * 14);
}

export const ConversationView: React.FC<ConversationViewProps> = ({
  conversation,
  targetAgentId,
  onChangeTargetAgent,
  history,
  outbox,
  requests,
  onOpenApproval,
  runs,
  sending,
  replyPending,
  error,
  polling,
  pollExhausted,
  onResumePolling,
  onSendMessage,
  onReply,
  currentPersona,
  loadSkills,
  agentOptions = [],
  tasks = [],
  onOpenTask,
}) => {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [inputValue, setInputValue] = useState('');
  const [composerMenuOpen, setComposerMenuOpen] = useState(false);
  const composerMenuRef = useRef<HTMLDivElement>(null);
  const composerMenuButtonRef = useRef<HTMLButtonElement>(null);

  // Menu "+" đóng khi bấm ra ngoài hoặc nhấn Esc (Esc trả focus về nút "+").
  useEffect(() => {
    if (!composerMenuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!composerMenuRef.current?.contains(event.target as Node)) setComposerMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setComposerMenuOpen(false);
      composerMenuButtonRef.current?.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [composerMenuOpen]);
  const [typedMessages, setTypedMessages] = useState<Record<string, string>>({});
  const [sidePanelOpen, setSidePanelOpen] = useState(true);
  const feedEndRef = useRef<HTMLDivElement>(null);
  const typingTimerRef = useRef<number | null>(null);

  const messageByRunId = React.useMemo(() => {
    const map = new Map<string, Message>();
    for (const message of history) {
      if (message.run_id) map.set(message.run_id, message);
    }
    return map;
  }, [history]);

  const topLevelRunIds = React.useMemo(
    () => new Set(requests.map((request) => request.run_id).filter((id): id is string => !!id)),
    [requests]
  );

  /* Run con (mọi cấp) của các request: kết quả của chúng chỉ hiện trong ActivityBlock, không thành
     tin nhắn riêng trong chat. */
  const childRunIds = React.useMemo(() => {
    const set = new Set<string>();
    for (const request of requests) {
      const root = request.run_id ? runs[request.run_id] : undefined;
      if (root) for (const { run } of descendantRuns(root, runs)) set.add(run.run_id);
    }
    return set;
  }, [requests, runs]);

  const visibleHistory = React.useMemo(
    () => history.filter((message) => !message.run_id || !childRunIds.has(message.run_id)),
    [history, childRunIds]
  );

  /* ActivityBlock đặt ngay sau tin nhắn giao việc của người dùng (cùng request_id); request chưa có
     tin nhắn người dùng trong history (vừa gửi) thì vẽ ở cuối luồng. */
  const userRequestIds = React.useMemo(
    () => new Set(visibleHistory.filter((m) => m.author_ref === currentPersona.id && m.request_id).map((m) => m.request_id!)),
    [visibleHistory, currentPersona.id]
  );
  const rootRunOf = (requestId: string | null | undefined) => {
    const request = requestId ? requests.find((item) => item.request_id === requestId) : undefined;
    return request?.run_id ? runs[request.run_id] : undefined;
  };
  const renderActivity = (run: RunView) => (
    <React.Fragment key={`activity-${run.run_id}`}>
      <ActivityBlock
        rootRun={run}
        runs={runs}
        messageByRunId={messageByRunId}
        devUser={currentPersona.id}
        onOpenApproval={onOpenApproval}
        tasks={tasks}
        onOpenTask={onOpenTask}
      />
      {/* Tranh luận (Spec 019): tổng hợp mặc định, mở rộng theo vòng, phân xử khi chờ requester. */}
      {[run, ...descendantRuns(run, runs).map((item) => item.run)]
        .filter((item) => item.has_debate)
        .map((item) => (
          <DebatePanel key={`debate-${item.run_id}`} run={item} devUser={currentPersona.id}
            busy={sending || replyPending} onJudge={onReply} />
        ))}
    </React.Fragment>
  );
  const hasActiveRootRun = requests.some((request) =>
    request.run_id && runs[request.run_id] && !TERMINAL_RUN_STATUSES.includes(runs[request.run_id].status)
  );

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [history, outbox, runs, typedMessages]);

  useEffect(() => {
    const latestAgentMessage = [...visibleHistory]
      .reverse()
      .find((message) => message.author_ref !== currentPersona.id && typeof message.text === 'string');

    setTypedMessages((current) => {
      const next = { ...current };
      for (const message of history) {
        if (message.author_ref === currentPersona.id || typeof message.text !== 'string') {
          next[message.message_id] = message.text ?? 'Nội dung đính kèm';
          continue;
        }
        if (next[message.message_id] === undefined) {
          next[message.message_id] = message.message_id === latestAgentMessage?.message_id ? '' : message.text;
        }
      }
      return next;
    });

    if (!latestAgentMessage?.text) return;
    const messageId = latestAgentMessage.message_id;
    const fullText = latestAgentMessage.text;

    if (typingTimerRef.current !== null) {
      window.clearTimeout(typingTimerRef.current);
      typingTimerRef.current = null;
    }

    let cursor = typedMessages[messageId]?.length ?? 0;
    if (cursor >= fullText.length) return;

    const typeNextChunk = () => {
      const currentChar = fullText[cursor] ?? '';
      const previousChar = fullText[Math.max(0, cursor - 1)] ?? '';
      const chunkSize = nextTypingChunkSize(fullText, cursor);
      cursor = Math.min(cursor + chunkSize, fullText.length);
      setTypedMessages((current) => ({ ...current, [messageId]: fullText.slice(0, cursor) }));

      if (cursor >= fullText.length) {
        typingTimerRef.current = null;
        return;
      }

      typingTimerRef.current = window.setTimeout(
        typeNextChunk,
        nextTypingDelay(currentChar || previousChar, previousChar, cursor)
      );
    };

    typingTimerRef.current = window.setTimeout(typeNextChunk, 180);

    return () => {
      if (typingTimerRef.current !== null) {
        window.clearTimeout(typingTimerRef.current);
        typingTimerRef.current = null;
      }
    };
  }, [history, visibleHistory, currentPersona.id]);

  const inputWait = Object.values(runs).find(
    run => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? '')
  );

  /* Run gốc của yêu cầu gần nhất: nguồn cho pop-up "Các bước / Đầu ra" trên thanh chat. */
  const latestRootRun = React.useMemo(() => {
    const latest = [...requests]
      .sort((a, b) => b.enqueue_sequence - a.enqueue_sequence)
      .find((request) => request.run_id && runs[request.run_id]);
    return latest ? runs[latest.run_id!] : undefined;
  }, [requests, runs]);

  const showSidePanel = sidePanelOpen && !!latestRootRun;

  const slash = useSkillSlashMenu({ value: inputValue, setValue: setInputValue, agentId: targetAgentId, loadSkills });

  const sendText = (text: string) => {
    const value = text.trim();
    if (!value || sending || replyPending) return;
    if (inputWait) onReply(inputWait, value);
    else onSendMessage(value);
    setInputValue('');
    setComposerMenuOpen(false);
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    sendText(inputValue);
  };

  const isEmpty = history.length === 0 && outbox.length === 0 && !polling && !error;
  const investigateGate = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').endsWith(':investigate');
  const debateJudgment = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').includes(':debate-judgment:');

  return (
    <div className={`relative mx-auto flex h-[calc(100vh-var(--topbar-height)-1.5rem)] gap-3 ${showSidePanel ? 'max-w-[88rem]' : 'max-w-6xl'}`}>
    <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--card)]">
      {latestRootRun && (
        <button
          type="button"
          onClick={() => setSidePanelOpen((value) => !value)}
          aria-pressed={sidePanelOpen}
          aria-label={sidePanelOpen ? 'Ẩn bảng tiến độ' : 'Hiện bảng tiến độ'}
          title={sidePanelOpen ? 'Ẩn bảng tiến độ' : 'Hiện bảng tiến độ'}
          className={`absolute right-3 top-3 z-10 flex h-8 w-8 items-center justify-center rounded-lg transition ${
            sidePanelOpen
              ? 'bg-[var(--blue-soft)] text-[var(--blue)]'
              : 'text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]'
          }`}
        >
          <MorphIcon icon={sidePanelOpen ? PanelRightClose : PanelRight} size={16} />
        </button>
      )}

      <div className={`flex-1 bg-[var(--background)] px-5 py-6 md:px-8 ${isEmpty ? 'overflow-hidden' : 'overflow-y-auto'}`}>
        {isEmpty && (
          <div className="flex min-h-full flex-col items-center justify-center pt-2 text-center">
            <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-[var(--secondary)] shadow-inner">
              <CaiMascot color="blue" anim="wave" scale={3} />
            </div>
            <h3 className="text-lg font-bold tracking-tight text-[var(--foreground)]">Chưa có hội thoại</h3>
            {!conversation && agentOptions.length > 0 && (
              <div className="mt-4 w-full max-w-xs text-left">
                <span className="mb-1 block text-xs font-medium text-[var(--muted-foreground)]">Agent đích</span>
                <Dropdown
                  aria-label="Agent đích"
                  width="full"
                  showCheckmark
                  value={targetAgentId}
                  onChange={onChangeTargetAgent}
                  options={agentOptions.map((agent) => ({ value: agent.agent_id, label: agent.name, sublabel: agent.agent_id }))}
                />
              </div>
            )}

            <div className="mt-6 grid w-full max-w-4xl grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {starterCards.map((card) => (
                <button
                  key={card.title}
                  type="button"
                  disabled={sending || replyPending}
                  onClick={() => sendText(card.prompt)}
                  className="group min-h-[124px] rounded-lg border border-[var(--border)] bg-[var(--card)] p-4 text-left shadow-xs transition hover:-translate-y-0.5 hover:border-[var(--blue)] hover:shadow-md disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <span className="mb-3 flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--blue-soft)] text-[var(--blue)]">
                    <MorphIcon icon={card.icon} size={18} />
                  </span>
                  <strong className="block text-sm font-bold leading-snug text-[var(--foreground)]">
                    {card.title}
                  </strong>
                  <span className="mt-2 block text-xs leading-5 text-[var(--muted-foreground)]">
                    {card.description}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        {!isEmpty && (
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-7">
            {visibleHistory.map(message => {
              const isOwnMessage = message.author_ref === currentPersona.id;
              const typedText = typedMessages[message.message_id] ?? '';
              const messageText = message.text ?? 'Nội dung đính kèm';
              const sourcesReady = typedText.length >= messageText.length;
              const tiedRun = message.run_id ? runs[message.run_id] : undefined;
              const isConclusion = !isOwnMessage && !!tiedRun && topLevelRunIds.has(message.run_id!) && tiedRun.status === 'succeeded';
              const activityRun = isOwnMessage ? rootRunOf(message.request_id) : undefined;

              return (
                <React.Fragment key={message.message_id}>
                <article
                  className={isOwnMessage ? 'flex justify-end' : 'flex items-start gap-3'}
                  aria-label={`Tin nhắn từ ${refDisplay(message.author_ref).label}`}
                >
                  {isOwnMessage ? (
                    <div className="max-w-[76%] py-1 text-left text-sm leading-6 text-[var(--foreground)] whitespace-pre-wrap break-words">
                      {messageText}
                    </div>
                  ) : (
                    <>
                      <div className="mt-1 flex h-8 w-8 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] text-[11px] font-bold">
                        AI
                      </div>
                      <div className="min-w-0 flex-1 pt-1">
                        <div className="mb-1 text-xs font-semibold text-[var(--foreground)]" title={message.author_ref}>
                          {refDisplay(message.author_ref).label}
                        </div>
                        {isConclusion ? (
                          <div>
                            <div className="text-[10px] font-bold uppercase tracking-wide text-[var(--blue)]">
                              Kết luận
                            </div>
                            <div className="mt-1 whitespace-pre-wrap break-words text-sm font-medium leading-7 text-[var(--foreground)]">
                              {typedText}
                            </div>
                          </div>
                        ) : (
                          <div className="whitespace-pre-wrap break-words text-sm leading-7 text-[var(--foreground)]">
                            {typedText}
                          </div>
                        )}
                        {sourcesReady && (
                          <MessageSources sources={message.source_refs} devUser={currentPersona.id} />
                        )}
                      </div>
                    </>
                  )}
                </article>
                {activityRun && renderActivity(activityRun)}
                </React.Fragment>
              );
            })}

            {outbox.map((message) => (
              <article key={message.localId} className="flex justify-end" aria-label="Tin nhắn đang gửi">
                <div className="flex max-w-[76%] flex-col items-end gap-1">
                  <div className="py-1 text-left text-sm leading-6 text-[var(--foreground)] whitespace-pre-wrap break-words">
                    {message.text}
                  </div>
                  <span className="px-2 text-[10px] text-[var(--muted-foreground)]">Đang gửi...</span>
                  {message.error && (
                    <div className="mt-1 w-full text-left">
                      <ApiErrorBanner error={message.error} />
                    </div>
                  )}
                </div>
              </article>
            ))}

            {requests
              .filter((request) => !userRequestIds.has(request.request_id))
              .map((request) => rootRunOf(request.request_id))
              .filter((run): run is RunView => !!run)
              .map(renderActivity)}

            <RequestNotices requests={requests} />
            {error && <ApiErrorBanner error={error} onRetry={onResumePolling} />}
            {polling && !hasActiveRootRun && (
              <div className="flex items-start gap-3">
                <div className="mt-1 flex h-8 w-8 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] text-[11px] font-bold">
                  AI
                </div>
                <div className="pt-2 text-sm text-[var(--muted-foreground)]">
                  Agent đang suy nghĩ...
                </div>
              </div>
            )}
            {pollExhausted && (
              <div role="alert" className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-[11px] text-[var(--amber)]">
                <span>Đã dừng theo dõi vì chưa có trạng thái cuối sau nhiều lần đọc. Có thể worker chưa chạy.</span>
                <button type="button" className="btn ghost text-xs" onClick={onResumePolling}>Tiếp tục theo dõi</button>
              </div>
            )}
          </div>
        )}

        <div ref={feedEndRef} />
      </div>

      {inputWait && (
        <div className="px-5 pb-2">
          <div
            role="status"
            className="mx-auto flex max-w-3xl items-start gap-2 rounded-2xl border border-[var(--amber)]/30 bg-[var(--amber-soft)] px-4 py-2.5 text-sm leading-6 text-[var(--foreground)]"
          >
            <MorphIcon icon={AlertCircle} size={16} className="mt-0.5 flex-none text-[var(--amber)]" />
            <span>
              {replyPending
                ? 'Đã nhận câu trả lời. Đang chờ agent tiếp tục…'
                : inputWait.wait_reason === 'access'
                  ? 'Agent đang thiếu quyền. Sau khi quyền được xử lý, trả lời để kiểm tra lại; câu trả lời không tự cấp quyền.'
                  : debateJudgment
                    ? t('debate.waitBanner')
                    : 'Agent đang cần thêm thông tin. Câu trả lời bên dưới sẽ tiếp tục công việc đang chờ.'}
            </span>
          </div>
          {investigateGate && !replyPending && (
            <div className="mx-auto mt-2 flex max-w-3xl gap-2" role="group" aria-label="Trả lời nhanh">
              <button type="button" className="btn primary !h-7 text-xs" disabled={sending}
                onClick={() => onReply(inputWait!, t('conversation.investigateYes'))}>
                {t('conversation.investigateYes')}
              </button>
              <button type="button" className="btn ghost !h-7 text-xs" disabled={sending}
                onClick={() => onReply(inputWait!, t('conversation.investigateNo'))}>
                {t('conversation.investigateNo')}
              </button>
            </div>
          )}
        </div>
      )}

      <div className="bg-[var(--card)] px-5 pb-3 pt-2">
        <ChatComposer
          compact
          onKeyDown={slash.onKeyDown}
          inputProps={slash.inputProps}
          popover={slash.menu}
          className="mx-auto w-full max-w-3xl"
          value={inputValue}
          onChange={setInputValue}
          onSubmit={handleSubmit}
          ariaLabel={t('conversation.placeholder', 'Nhập yêu cầu gửi cho đội tác tử...')}
          placeholder="Nhập tin nhắn của bạn"
          leading={
            <div ref={composerMenuRef} className="relative flex-none">
              <button
                ref={composerMenuButtonRef}
                type="button"
                className="flex h-7 w-7 items-center justify-center rounded-full text-base font-medium text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
                aria-label="Mở công cụ soạn tin"
                aria-expanded={composerMenuOpen}
                onClick={() => setComposerMenuOpen((value) => !value)}
              >
                +
              </button>
              {composerMenuOpen && (
                <div className="absolute bottom-10 left-0 z-20 w-44 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] p-1.5 shadow-lg">
                  <button
                    type="button"
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-[var(--foreground)] transition hover:bg-[var(--secondary)]"
                    onClick={() => setComposerMenuOpen(false)}
                  >
                    <MorphIcon icon={Paperclip} size={16} />
                    <span>Đính kèm</span>
                  </button>
                  <button
                    type="button"
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-[var(--foreground)] transition hover:bg-[var(--secondary)]"
                    onClick={() => setComposerMenuOpen(false)}
                  >
                    <MorphIcon icon={Grid2X2} size={16} />
                    <span>Công cụ</span>
                  </button>
                </div>
              )}
            </div>
          }
          trailing={
            <button
              type="submit"
              disabled={!inputValue.trim() || sending || replyPending}
              aria-label={sending ? 'Đang gửi...' : inputWait ? 'Trả lời agent' : t('conversation.send', 'Gửi')}
              className="flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
            >
              <MorphIcon icon={Send} size={13} />
            </button>
          }
        />
      </div>
    </div>
    {showSidePanel && latestRootRun && (
      <aside
        aria-label="Tiến độ, đầu ra và ngữ cảnh"
        className="no-scrollbar absolute right-0 top-0 z-20 max-h-full w-[300px] self-start overflow-y-auto rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-lg md:static md:flex-none md:shadow-none"
      >
        <RunSidePanel rootRun={latestRootRun} runs={runs} messageByRunId={messageByRunId} />
      </aside>
    )}
    </div>
  );
};
