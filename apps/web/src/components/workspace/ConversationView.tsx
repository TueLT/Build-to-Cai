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
import { RUN_STATUS_LABEL, RUN_STATUS_TONE, TERMINAL_RUN_STATUSES, WAIT_REASON_LABEL } from './apiLabels';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import {
  AlertCircle,
  BarChart3,
  ChevronDown,
  ChevronRight,
  FileText,
  Grid2X2,
  ListTodo,
  MessageSquare,
  Paperclip,
  Send,
  ShieldCheck,
  Zap,
} from 'lucide';

/** Tin nhan nguoi dung da gui trong phien hien tai (local echo cua POST /messages). */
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
  const feedEndRef = useRef<HTMLDivElement>(null);
  const typingTimerRef = useRef<number | null>(null);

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
      <div className="flex items-center justify-end px-6 py-3">
        <Dropdown
          options={agentOptions}
          value={targetAgentId}
          onChange={onChangeTargetAgent}
          disabled={Boolean(conversation) || sending}
          aria-label="Chọn agent đích"
          size="sm"
          align="right"
        />
      </div>

      <div className={`flex-1 bg-[var(--background)] px-5 py-6 md:px-8 ${isEmpty ? 'overflow-hidden' : 'overflow-y-auto'}`}>
        {isEmpty && (
          <div className="flex min-h-full flex-col items-center justify-center pt-2 text-center">
            <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-[var(--secondary)] text-[var(--muted-foreground)] shadow-inner">
              <MorphIcon icon={MessageSquare} size={28} />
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
            {(() => {
              // Gắn tiến độ (run tree) ngay sau message cuối của chính request đó, tránh dồn hết
              // các request trong 1 hội thoại thành một khối dính vào nhau ở cuối trang.
              const lastIndexForRequest = new Map<string, number>();
              history.forEach((message, index) => {
                if (message.request_id) lastIndexForRequest.set(message.request_id, index);
              });
              const attached = new Set(lastIndexForRequest.keys());
              const leftoverRequests = requests.filter(request => !attached.has(request.request_id));

              const renderProgress = (request: RequestView) => (
                <RequestProgress key={request.request_id} request={request} runs={runs} onOpenApproval={onOpenApproval} />
              );

              return (
                <>
                  {history.map((message, index) => {
                    const isOwnMessage = message.author_ref === currentPersona.id;
                    const typedText = typedMessages[message.message_id] ?? '';
                    const messageText = message.text ?? 'Nội dung đính kèm';
                    const sourcesReady = typedText.length >= messageText.length;
                    const request = message.request_id && lastIndexForRequest.get(message.request_id) === index
                      ? requests.find(item => item.request_id === message.request_id)
                      : undefined;
                    return (
                      <React.Fragment key={message.message_id}>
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
                                <div className="whitespace-pre-wrap break-words text-sm leading-7 text-[var(--foreground)]">
                                  {typedText}
                                </div>
                                {sourcesReady && (
                                  <MessageSources sources={message.source_refs} devUser={currentPersona.id} />
                                )}
                              </div>
                            </>
                          )}
                        </article>
                        {request && renderProgress(request)}
                      </React.Fragment>
                    );
                  })}
                  {leftoverRequests.map(renderProgress)}
                </>
              );
            })()}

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

      <form onSubmit={handleSubmit} className="bg-[var(--card)] px-5 pb-5 pt-3">
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-2 rounded-[28px] border border-[var(--border)] bg-[var(--background)] p-2.5 pl-5 shadow-xs transition-colors focus-within:border-[var(--foreground)]/25">
          <input
            type="text"
            value={inputValue}
            onChange={(event) => setInputValue(event.target.value)}
            aria-label={t('conversation.placeholder', 'Nhập yêu cầu gửi cho đội tác tử...')}
            placeholder="Nhập tin nhắn của bạn"
            className="w-full border-0 bg-transparent py-1.5 text-sm text-[var(--foreground)] outline-none placeholder:text-[var(--muted-foreground)]"
          />

          <div className="flex items-center gap-1.5">
            <div className="relative">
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
            <span className="flex-1" />
            <button
              type="submit"
              disabled={!inputValue.trim() || sending || replyPending}
              aria-label={sending ? 'Đang gửi...' : inputWait ? 'Trả lời agent' : t('conversation.send', 'Gửi')}
              className="flex h-9 w-9 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
            >
              <MorphIcon icon={Send} size={16} />
            </button>
          </div>
        </div>
      </form>
    </div>
  );
};

/** Gộp cây run thành danh sách phẳng để đếm tổng agent/số thất bại và tìm phiếu duyệt đang chờ. */
function flattenRunTree(run: RunView, runs: Record<string, RunView>, ancestors: string[] = []): RunView[] {
  if (ancestors.includes(run.run_id)) return [];
  const next = [...ancestors, run.run_id];
  return [run, ...run.child_refs.flatMap(id => (runs[id] ? flattenRunTree(runs[id], runs, next) : []))];
}

/** Thu nhỏ tiến độ 1 request thành 1 dòng tóm tắt; mặc định mở khi còn chạy hoặc cần người xử lý. */
function RequestProgress({ request, runs, onOpenApproval }: {
  request: RequestView; runs: Record<string, RunView>; onOpenApproval: (id: string) => void;
}) {
  const root = request.run_id ? runs[request.run_id] : undefined;
  const flat = root ? flattenRunTree(root, runs) : [];
  const needsAttention = flat.some(run => run.status === 'waiting_human');
  const isActive = flat.some(run => !TERMINAL_RUN_STATUSES.includes(run.status));
  const [expanded, setExpanded] = useState(needsAttention || isActive);

  if (!root) return <p className="text-sm text-[var(--muted-foreground)]">Yêu cầu: {request.status}</p>;

  const failedCount = flat.filter(run => run.status === 'failed').length;
  const pendingApproval = flat.find(run => run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id);

  return (
    <section className="space-y-2" aria-label="Tiến độ công việc">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => setExpanded(value => !value)}
          aria-expanded={expanded}
          className="flex flex-1 items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--secondary)]/50 px-3 py-1.5 text-left text-xs transition hover:bg-[var(--secondary)]"
        >
          <MorphIcon icon={expanded ? ChevronDown : ChevronRight} size={13} className="flex-none text-[var(--muted-foreground)]" />
          <span className={`status ${RUN_STATUS_TONE[root.status]}`}><span className="dot" />{RUN_STATUS_LABEL[root.status]}</span>
          <span className="font-medium text-[var(--foreground)]">{root.agent_ref}</span>
          {failedCount > 0 && (
            <span className="text-[var(--muted-foreground)]">· {failedCount} thất bại</span>
          )}
        </button>
        {!expanded && pendingApproval && (
          <button
            type="button"
            onClick={() => onOpenApproval(pendingApproval.proposal_id!)}
            className="btn primary !h-7 !px-3 text-xs inline-flex flex-none items-center gap-1.5"
          >
            <MorphIcon icon={ShieldCheck} size={13} /> Mở phiếu duyệt
          </button>
        )}
      </div>
      {expanded && (
        <div className="pl-1">
          <RunTree run={root} runs={runs} onOpenApproval={onOpenApproval} />
        </div>
      )}
    </section>
  );
}

function RunTree({ run, runs, onOpenApproval, ancestors = [] }: {
  run: RunView; runs: Record<string, RunView>; onOpenApproval: (id: string) => void; ancestors?: string[];
}) {
  if (ancestors.includes(run.run_id)) return null;
  return <div className="space-y-2" aria-label={`Tiến độ ${run.agent_ref}`}>
    <div className="flex items-center gap-2 flex-wrap">
      <span className="font-medium break-all">{run.agent_ref}</span>
      <span className={`status ${RUN_STATUS_TONE[run.status]}`}><span className="dot" />{RUN_STATUS_LABEL[run.status]}</span>
      {run.config_version && <span className="text-xs break-all" title={run.config_version}>Config {run.agent_config_revision != null ? `v${run.agent_config_revision} · ` : ''}{run.config_version.slice(0, 12)}</span>}
      {run.wait_reason && <span>({WAIT_REASON_LABEL[run.wait_reason]})</span>}
      {run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id &&
        <button type="button" onClick={() => onOpenApproval(run.proposal_id!)} className="btn primary !h-7 !px-3 text-xs inline-flex items-center gap-1.5">
          <MorphIcon icon={ShieldCheck} size={13} /> Mở phiếu duyệt
        </button>}
    </div>
    {run.child_refs.map(id => runs[id] && <div key={id} className="pl-3 border-l border-[var(--border)]">
      <RunTree run={runs[id]} runs={runs} onOpenApproval={onOpenApproval} ancestors={[...ancestors, run.run_id]} />
    </div>)}
  </div>;
}
