import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Persona } from '../../types/cai-workspace';
import type {
  ApiError,
  Message,
  ConversationView as ConversationResource,
  RequestView,
  RunView,
} from '../../api/client';
import { MessageSources } from './MessageSources';
import { TARGET_AGENTS } from '../../api/identities';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import {
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  STATUS_TONE_COLOR_VAR,
  TERMINAL_RUN_STATUSES,
  WAIT_REASON_LABEL,
} from './apiLabels';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import { ChatComposer } from '../common/ChatComposer';
import { CaiMascot } from '../common/CaiMascot';
import {
  AlertCircle,
  BarChart3,
  Check,
  FileText,
  Grid2X2,
  ListTodo,
  Paperclip,
  Send,
  ShieldCheck,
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
  onReply: (run: RunView, text: string) => void;
  currentPersona: Persona;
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

const COMPACT_RUN_STATUS_LABEL: Record<RunView['status'], string> = {
  queued: 'Chờ nhận',
  running: 'Đang làm',
  waiting_children: 'Đang làm',
  waiting_human: 'Chờ xử lý',
  succeeded: 'Xong',
  failed: 'Lỗi',
  cancelled: 'Đã hủy',
};

const AGENT_AVATAR_COLOR_VARS = ['--blue', '--green', '--amber', '--purple'] as const;

function agentInitials(agentRef: string): string {
  const label = agentRef.replace(/^agent-/, '');
  const parts = label.split('-').filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return label.slice(0, 2).toUpperCase();
}

function agentAvatarColor(agentRef: string): string {
  let hash = 0;
  for (let i = 0; i < agentRef.length; i += 1) hash = (hash * 31 + agentRef.charCodeAt(i)) >>> 0;
  return `var(${AGENT_AVATAR_COLOR_VARS[hash % AGENT_AVATAR_COLOR_VARS.length]})`;
}

function collectRuns(run: RunView, runs: Record<string, RunView>, ancestors: string[] = []): RunView[] {
  if (ancestors.includes(run.run_id)) return [];
  const children = run.child_refs.flatMap((id) =>
    runs[id] ? collectRuns(runs[id], runs, [...ancestors, run.run_id]) : []
  );
  return [run, ...children];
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
}) => {
  const { t } = useTranslation();
  const [inputValue, setInputValue] = useState('');
  const [composerMenuOpen, setComposerMenuOpen] = useState(false);
  const [typedMessages, setTypedMessages] = useState<Record<string, string>>({});
  const [expandedRunIds, setExpandedRunIds] = useState<Set<string>>(new Set());
  const feedEndRef = useRef<HTMLDivElement>(null);
  const typingTimerRef = useRef<number | null>(null);

  const toggleRunDetail = (runId: string) => {
    setExpandedRunIds((current) => {
      const next = new Set(current);
      if (next.has(runId)) next.delete(runId); else next.add(runId);
      return next;
    });
  };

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

  /* run_id của các request đã có tin kết luận trong history — WorkList tương ứng được vẽ ngay
     trước tin đó (xem trong history.map), nên phần "Tiến độ công việc" ở cuối bỏ qua chúng để
     không hiện trùng hai lần. */
  const conclusionRunIds = React.useMemo(() => {
    const set = new Set<string>();
    for (const message of history) {
      if (message.run_id && topLevelRunIds.has(message.run_id) && runs[message.run_id]?.status === 'succeeded') {
        set.add(message.run_id);
      }
    }
    return set;
  }, [history, topLevelRunIds, runs]);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [history, outbox, runs, typedMessages]);

  useEffect(() => {
    const latestAgentMessage = [...history]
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
  }, [history, currentPersona.id]);

  const inputWait = Object.values(runs).find(
    run => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? '')
  );

  /* Tiến độ của request gốc chưa xong (nếu có), để hiện thanh k/N tác vụ phía trên composer. */
  const activeWorkProgress = React.useMemo(() => {
    const activeRootRun = requests
      .map((request) => (request.run_id ? runs[request.run_id] : undefined))
      .find((run) => run && !TERMINAL_RUN_STATUSES.includes(run.status));
    if (!activeRootRun) return null;
    const childRuns = collectRuns(activeRootRun, runs).filter((run) => run.run_id !== activeRootRun.run_id);
    if (childRuns.length === 0) return null;
    const done = childRuns.filter((run) => run.status === 'succeeded').length;
    return { total: childRuns.length, done, runs: childRuns };
  }, [requests, runs]);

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
  const agentOptions = TARGET_AGENTS.map((agent) => ({ value: agent.id, label: agent.label }));

  return (
    <div className="flex h-[calc(100vh-var(--topbar-height)-4rem)] max-w-6xl mx-auto flex-col overflow-hidden bg-[var(--card)]">

      <div className={`flex-1 bg-[var(--background)] px-5 py-6 md:px-8 ${isEmpty ? 'overflow-hidden' : 'overflow-y-auto'}`}>
        {isEmpty && (
          <div className="flex min-h-full flex-col items-center justify-center pt-2 text-center">
            <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-[var(--secondary)] shadow-inner">
              <CaiMascot color="blue" anim="wave" scale={3} />
            </div>
            <h3 className="text-lg font-bold tracking-tight text-[var(--foreground)]">Chưa có hội thoại</h3>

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
            {history.map(message => {
              const isOwnMessage = message.author_ref === currentPersona.id;
              const typedText = typedMessages[message.message_id] ?? '';
              const messageText = message.text ?? 'Nội dung đính kèm';
              const sourcesReady = typedText.length >= messageText.length;
              const tiedRun = message.run_id ? runs[message.run_id] : undefined;
              const isConclusion = !isOwnMessage && !!tiedRun && topLevelRunIds.has(message.run_id!) && tiedRun.status === 'succeeded';

              return (
                <React.Fragment key={message.message_id}>
                  {isConclusion && (
                    <WorkList
                      rootRun={tiedRun!}
                      runs={runs}
                      messageByRunId={messageByRunId}
                      typedMessages={typedMessages}
                      expandedRunIds={expandedRunIds}
                      onToggleRun={toggleRunDetail}
                      onOpenApproval={onOpenApproval}
                    />
                  )}
                <article
                  className={isOwnMessage ? 'flex justify-end' : 'flex items-start gap-3'}
                  aria-label={`Tin nhắn từ ${message.author_ref}`}
                >
                  {isOwnMessage ? (
                    <div className="max-w-[76%] rounded-[1.35rem] bg-[var(--secondary)] px-4 py-2.5 text-left text-sm leading-6 text-[var(--foreground)] shadow-xs whitespace-pre-wrap break-words">
                      {messageText}
                    </div>
                  ) : (
                    <>
                      <div className="mt-1 flex h-8 w-8 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] text-[11px] font-bold">
                        AI
                      </div>
                      <div className="min-w-0 flex-1 pt-1">
                        <div className="mb-1 text-xs font-semibold text-[var(--foreground)]">
                          {message.author_ref}
                        </div>
                        {isConclusion ? (
                          <div className="rounded-xl border border-[var(--blue)]/25 bg-[var(--blue-soft)] px-4 py-3">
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
                </React.Fragment>
              );
            })}

            {outbox.map((message) => (
              <article key={message.localId} className="flex justify-end" aria-label="Tin nhắn đang gửi">
                <div className="flex max-w-[76%] flex-col items-end gap-1">
                  <div className="rounded-[1.35rem] bg-[var(--secondary)] px-4 py-2.5 text-left text-sm leading-6 text-[var(--foreground)] shadow-xs whitespace-pre-wrap break-words">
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

            {error && <ApiErrorBanner error={error} onRetry={onResumePolling} />}
            {polling && (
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

        {requests.some(request => !request.run_id || !conclusionRunIds.has(request.run_id)) && (
          <section className="mx-auto mt-5 w-full max-w-3xl space-y-3" aria-label="Tiến độ công việc">
            {requests
              .filter(request => !request.run_id || !conclusionRunIds.has(request.run_id))
              .map(request => request.run_id && runs[request.run_id]
                ? (
                  <WorkList
                    key={request.request_id}
                    rootRun={runs[request.run_id]}
                    runs={runs}
                    messageByRunId={messageByRunId}
                    typedMessages={typedMessages}
                    expandedRunIds={expandedRunIds}
                    onToggleRun={toggleRunDetail}
                    onOpenApproval={onOpenApproval}
                  />
                )
                : <p key={request.request_id} className="text-sm text-[var(--muted-foreground)]">Yêu cầu: {request.status}</p>)}
          </section>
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
                  : 'Agent đang cần thêm thông tin. Câu trả lời bên dưới sẽ tiếp tục công việc đang chờ.'}
            </span>
          </div>
        </div>
      )}

      <div className="bg-[var(--card)] px-5 pb-5 pt-3">
        {activeWorkProgress && (
          <div className="mx-auto mb-2.5 flex w-full max-w-3xl items-center gap-2.5 px-1 text-[11px] text-[var(--muted-foreground)]">
            <span className="flex-none">
              {activeWorkProgress.done}/{activeWorkProgress.total} tác vụ đã xong
            </span>
            <span className="flex flex-1 gap-1" aria-hidden="true">
              {activeWorkProgress.runs.map((run) => (
                <span
                  key={run.run_id}
                  className="h-1 flex-1 rounded-full"
                  style={{ background: run.status === 'succeeded' ? 'var(--blue)' : 'var(--border)' }}
                />
              ))}
            </span>
          </div>
        )}
        <ChatComposer
          className="mx-auto w-full max-w-3xl"
          value={inputValue}
          onChange={setInputValue}
          onSubmit={handleSubmit}
          ariaLabel={t('conversation.placeholder', 'Nhập yêu cầu gửi cho đội tác tử...')}
          placeholder="Nhập tin nhắn của bạn"
          leading={
            <div className="relative flex-none">
              <button
                type="button"
                className="flex h-8 w-8 items-center justify-center rounded-full text-lg font-medium text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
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
              className="flex h-9 w-9 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
            >
              <MorphIcon icon={Send} size={16} />
            </button>
          }
        />
      </div>
    </div>
  );
};

function WorkList({ rootRun, runs, messageByRunId, typedMessages, expandedRunIds, onToggleRun, onOpenApproval }: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  messageByRunId: Map<string, Message>;
  typedMessages: Record<string, string>;
  expandedRunIds: Set<string>;
  onToggleRun: (runId: string) => void;
  onOpenApproval: (proposalId: string) => void;
}) {
  const rows = collectRuns(rootRun, runs);
  return (
    <div className="overflow-hidden rounded-xl border border-[var(--border)]" aria-label={`Tiến độ ${rootRun.agent_ref}`}>
      {rows.map((run, index) => {
        /* Run gốc đã có tin nhắn thật của nó hiện đầy đủ ở trên (bubble thường hoặc card kết
           luận) — không lấy lại message ở đây để tránh lặp lại đúng một đoạn text hai lần. */
        const isRoot = run.run_id === rootRun.run_id;
        const message = isRoot ? undefined : messageByRunId.get(run.run_id);
        const detailText = message?.text ? (typedMessages[message.message_id] ?? message.text) : null;
        const expanded = expandedRunIds.has(run.run_id);
        const isWorking = run.status === 'running' || run.status === 'waiting_children';
        const contentLine = isWorking
          ? RUN_STATUS_LABEL[run.status]
          : run.status === 'waiting_human' && run.wait_reason
            ? WAIT_REASON_LABEL[run.wait_reason]
            : detailText;

        return (
          <div
            key={run.run_id}
            className={`flex items-start gap-2.5 px-3 py-2.5 ${index > 0 ? 'border-t border-[var(--border)]' : ''}`}
          >
            <span
              className="mt-0.5 flex h-5 w-5 flex-none items-center justify-center rounded-md text-[9px] font-bold text-white"
              style={{ background: agentAvatarColor(run.agent_ref) }}
              aria-hidden="true"
            >
              {agentInitials(run.agent_ref)}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-[var(--foreground)]">
                <span className="truncate">{run.agent_ref}</span>
                <span className="font-mono text-[10px] font-normal text-[var(--muted-foreground)]" title={run.run_id}>
                  {run.run_id.slice(0, 8)}
                </span>
                {run.config_version && (
                  <span className="text-[10px] font-normal text-[var(--muted-foreground)]" title={run.config_version}>
                    Config {run.agent_config_revision != null ? `v${run.agent_config_revision} · ` : ''}{run.config_version.slice(0, 8)}
                  </span>
                )}
              </div>
              {contentLine && (
                <div className={`mt-0.5 truncate text-xs text-[var(--muted-foreground)]`}>
                  {isWorking && (
                    <span className="mr-1.5 inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-[var(--blue)]" aria-hidden="true" />
                  )}
                  {contentLine}
                </div>
              )}
              {run.status === 'succeeded' && detailText && (
                <button
                  type="button"
                  className="btn ghost !h-6 !px-1.5 mt-1 text-[11px]"
                  aria-expanded={expanded}
                  onClick={() => onToggleRun(run.run_id)}
                >
                  {expanded ? 'Ẩn chi tiết' : 'Chi tiết'}
                </button>
              )}
              {expanded && detailText && (
                <p className="mt-1.5 whitespace-pre-wrap break-words border-l-2 border-[var(--border)] pl-2.5 text-xs text-[var(--muted-foreground)]">
                  {detailText}
                </p>
              )}
            </div>
            <div className="flex flex-none flex-col items-end gap-1">
              <span
                className="inline-flex items-center gap-1 whitespace-nowrap text-[11px] font-medium"
                style={{ color: STATUS_TONE_COLOR_VAR[RUN_STATUS_TONE[run.status]] }}
              >
                {run.status === 'succeeded' && <MorphIcon icon={Check} size={12} />}
                {COMPACT_RUN_STATUS_LABEL[run.status]}
              </span>
              {run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id && (
                <button
                  type="button"
                  onClick={() => onOpenApproval(run.proposal_id!)}
                  className="btn primary !h-7 !px-2.5 text-xs inline-flex items-center gap-1"
                >
                  <MorphIcon icon={ShieldCheck} size={12} /> Mở phiếu duyệt
                </button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
